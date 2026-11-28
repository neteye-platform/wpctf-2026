"""Database access for the ledger service."""
#R# Two connection paths, deliberately separate:
#R#
#R# * SQLAlchemy engine/session bound to the ledger_app role — everything
#R#   normal (intake persistence, public reads, the parameterized ordinary
#R#   annotator).
#R# * A raw psycopg connection helper (raw_psycopg_connection) used ONLY by
#R#   the reserve-annotation writer in app.annotate (ADR-0006). The sink is
#R#   raw SQL by intentional design; routing everything through one obvious
#R#   helper keeps the flaw in exactly one auditable place.
#R#
#R# DSN resolution (frozen contract § PostgreSQL):
#R#   env LEDGER_DATABASE_URL wins; otherwise build
#R#   postgresql+psycopg://ledger_app:${LEDGER_DB_PASSWORD}@localhost:5432/challenge.
#R#
#R# The engine is created lazily and cached per URL so tests can repoint the env
#R# var without re-importing the app package.
from __future__ import annotations

import contextlib
from typing import Iterator
from urllib.parse import quote_plus

import psycopg
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

_env_cache: dict[str, str] = {}
_engines: dict[str, Engine] = {}


def _env(name: str) -> str:
    import os

    value = os.environ.get(name, "")
    if value != _env_cache.get(name):
        _env_cache[name] = value
        _engines.clear()  # env moved (test repointing): rebuild engines lazily
    return value


def sqlalchemy_url() -> str:
    """URL for SQLAlchemy, always on the psycopg3 driver."""
    url = _env("LEDGER_DATABASE_URL").strip()
    if url:
        for scheme in ("postgresql://", "postgres://"):
            if url.startswith(scheme):
                url = f"{scheme[:-3]}+psycopg://{url[len(scheme):]}"
                break
        return url
    password = _env("LEDGER_DB_PASSWORD")
    return (
        f"postgresql+psycopg://ledger_app:{quote_plus(password)}"
        f"@localhost:5432/challenge"
    )


def psycopg_dsn() -> str:
    """Plain libpq/psycopg3 DSN (no SQLAlchemy ``+psycopg`` driver suffix)."""
    url = sqlalchemy_url()
    scheme, sep, rest = url.partition("://")
    return f"{scheme.removesuffix('+psycopg')}://{rest}" if sep else url


def get_engine() -> Engine:
    url = sqlalchemy_url()
    engine = _engines.get(url)
    if engine is None:
        engine = create_engine(url, pool_pre_ping=True)
        _engines[url] = engine
    return engine


def make_session() -> Session:
    """New ORM session on the ``ledger_app`` engine. Caller closes it."""
    return Session(get_engine())


@contextlib.contextmanager
def raw_psycopg_connection() -> Iterator[psycopg.Connection]:
    """Raw psycopg3 connection; the caller's with-block commits on clean exit and rolls back on any error."""
    #R# For the reserve-annotation sink only.
    #R#
    #R# Not autocommit: the with connection block commits on clean exit and
    #R# rolls back on any error (e.g. statement_timeout), as ADR-0006 requires.
    with psycopg.connect(psycopg_dsn()) as conn:
        yield conn
