"""Shared fixtures for the challenge test harness.

Ledger-lane fixtures (Phase 2). Other lanes' fixtures may be added alongside.

Ledger integration tests need a disposable Postgres whose `challenge`
database was initialized from src/db/{00-init,10-schema,20-seed}.sql and is
reachable by the ledger_app role. It is located through the environment
variable:

    LEDGER_TEST_DATABASE_URL  e.g.
        postgresql://ledger_app:ledgerpw@localhost:5433/challenge

When the variable is absent (or the database is unreachable/uninitialized)
the dependent tests SKIP with a clear marker — they never hard-fail a suite
run that simply has no database.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
SRC_DIR = TESTS_DIR.parent
LEDGER_DIR = SRC_DIR / "ledger"

DSN_ENV = "LEDGER_TEST_DATABASE_URL"
DSN_MISSING_MSG = (
    f"no disposable Postgres for ledger tests: set {DSN_ENV} to a database "
    "initialized from src/db/*.sql (e.g. "
    "postgresql://ledger_app:<LEDGER_DB_PASSWORD>@localhost:5433/challenge)"
)
DSN_UNREACHABLE_MSG = (
    f"{DSN_ENV} is set but the database is unreachable or uninitialized "
    "(run src/db/00-init.sql, 10-schema.sql, 20-seed.sql against it first)"
)


@pytest.fixture(scope="session")
def ledger_dsn() -> str:
    dsn = (os.environ.get(DSN_ENV) or "").strip()
    if not dsn:
        pytest.skip(DSN_MISSING_MSG)
    return dsn


@pytest.fixture()
def db(ledger_dsn):
    """Autocommit raw psycopg connection used to CLEAN and INSPECT state.

    Kept separate from the app's connections so assertions observe
    committed reality (the reserve-annotation sink commits in its own
    transaction, apart from the intake transaction).
    """
    psycopg = pytest.importorskip("psycopg")
    try:
        conn = psycopg.connect(ledger_dsn, autocommit=True)
    except Exception as exc:
        pytest.skip(f"{DSN_UNREACHABLE_MSG}: {exc}")
    try:
        conn.execute("SELECT 1 FROM ledger.accounts LIMIT 1")
    except Exception as exc:
        conn.close()
        pytest.skip(f"{DSN_UNREACHABLE_MSG}: {exc}")
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture()
def clean_db(db):
    """Deterministic per-test state: empty mutable ledger tables. Accounts and
    fx_annotation_templates are static seed data (src/db/20-seed.sql) and
    are preserved. ledger_app has DELETE on ledger.* (no TRUNCATE, and NO
    DELETE on shared.* — the shared feed is never cleaned; use the
    shared_baseline fixture to diff what a test added)."""
    db.execute("DELETE FROM ledger.settlement_line_verdicts")
    db.execute("DELETE FROM ledger.movements")
    db.execute("DELETE FROM ledger.fx_ordinary_annotations")
    db.execute("DELETE FROM ledger.settlements")
    return db


@pytest.fixture()
def shared_baseline(clean_db) -> int:
    """Max shared.rate_annotations.annotation_id before a test runs; rows with
    a greater annotation_id were created by that test (ledger_app cannot
    DELETE from shared, so we diff instead of clean)."""
    return clean_db.execute(
        "SELECT COALESCE(max(annotation_id), 0) FROM shared.rate_annotations"
    ).fetchone()[0]


@pytest.fixture()
def client(ledger_dsn, clean_db, monkeypatch):
    """FastAPI TestClient for the ledger app, pointed at the test database.

    The app reads the DSN lazily from LEDGER_DATABASE_URL (app/db.py), so
    setting the env var here is sufficient; no app re-import dance needed
    beyond putting src/ledger on sys.path for the `app` package.
    """
    monkeypatch.setenv("LEDGER_DATABASE_URL", ledger_dsn)
    if str(LEDGER_DIR) not in sys.path:
        sys.path.insert(0, str(LEDGER_DIR))
    try:
        from fastapi.testclient import TestClient

        from app.main import app
    except ImportError as exc:  # deps come from src/ledger/requirements.txt
        pytest.skip(f"ledger service dependencies unavailable: {exc}")
    return TestClient(app)
