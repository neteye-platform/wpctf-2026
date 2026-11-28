"""Cross-currency annotation routing for posted movements."""
#R# --- maintainer notes (ADR-0006; stripped from the player drop) ---
#R# THE ONLY module (and the only place in the whole service) that may know about
#R# the reserve currency: phase-3 annotation routing after a movement has been
#R# posted. Pipeline phases 1-2 stay generic (see app.currency).
#R#
#R# Routing rules:
#R#   * same-currency movement                    -> no annotation
#R#   * cross-currency, not touching the reserve  -> ORDINARY, safe path:
#R#       parameterized ORM insert into ledger.fx_ordinary_annotations of a
#R#       fixed template text. Never raw MEMO interpolation, never
#R#       shared.rate_annotations.
#R#   * cross-currency touching the reserve       -> the reserve annotator below.
#R#
#R# The reserve annotator is an INTENTIONALLY VULNERABLE raw-SQL writer
#R# (Implements ADR-0006): the settlement MEMO is interpolated RAW into a quoted
#R# predicate. movement_id is bound; the MEMO is concatenated on a single physical
#R# line so a "--" in the payload comments out the trailing "';". It runs in its
#R# own psycopg transaction with a 500ms statement timeout and rolls back on
#R# error; the posted movement is committed separately and survives a writer
#R# failure.
from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.db import raw_psycopg_connection

#: Reserve knowledge is confined to this routing module (contract pin).
RESERVE_CURRENCY = "XDR"

#: Template row whose fixed text annotates ordinary conversions (parameterized path).
ORDINARY_ANNOTATION_CODE = "FXSTD"
_ORDINARY_FALLBACK = "Standard FX conversion applied"


def crosses_reserve(debit_currency: str, credit_currency: str) -> bool:
    """True when the movement crosses into/out of the reserve currency."""
    return debit_currency != credit_currency and RESERVE_CURRENCY in (
        debit_currency,
        credit_currency,
    )


def route_annotation(
    session: Session,
    *,
    movement: models.Movement,
    debit_currency: str,
    credit_currency: str,
    memo: Optional[str],
) -> None:
    """Routing for one applied movement (call after it is flushed)."""
    if debit_currency == credit_currency:
        return  # same-currency movement needs no annotation
    if crosses_reserve(debit_currency, credit_currency):
        write_reserve_annotation(movement.movement_id, memo or "")
    else:
        write_ordinary_annotation(session, movement.movement_id)


# ---------------------------------------------------------------------------
# Ordinary (safe) path — parameterized, template-derived text only.
# ---------------------------------------------------------------------------

def write_ordinary_annotation(session: Session, movement_id: int) -> None:
    text = session.scalars(
        select(models.FxAnnotationTemplate.annotation).where(
            models.FxAnnotationTemplate.code == ORDINARY_ANNOTATION_CODE
        )
    ).first()
    session.add(
        models.FxOrdinaryAnnotation(
            movement_id=movement_id,
            annotation=text or _ORDINARY_FALLBACK,
        )
    )
    # The player MEMO is NEVER interpolated here and this path never writes
    # shared.rate_annotations (frozen contract pin).


# ---------------------------------------------------------------------------
# Reserve path — raw SQL. INTENTIONAL SQL INJECTION SINK (ADR-0006).
# ---------------------------------------------------------------------------

def _build_reserve_annotation_sql(memo: str) -> str:
    """Build the reserve-annotation INSERT statement."""
    #R# ADR-0006 (Implements): this is the intentional flaw, kept in one helper.
    #R# The player-supplied settlement MEMO is string-concatenated into the quoted
    #R# t.code predicate — no escaping, no parameterization for the MEMO. The whole
    #R# statement is ONE physical line so that the "--" of the approved payload
    #R# comments out the trailing "';". movement_id stays a bound psycopg parameter.
    #R# Phase-1 MEMO admission (no control chars, <=256 chars, no "<"/">") is what
    #R# keeps this on a single line.
    return (
        "INSERT INTO shared.rate_annotations (movement_id, annotation) "
        "SELECT %(movement_id)s, t.annotation "
        "FROM ledger.fx_annotation_templates AS t "
        "WHERE t.code = '" + memo + "';"
    )


def write_reserve_annotation(movement_id: int, memo: str) -> None:
    """Execute the reserve-annotation write in its own transaction.

    Any error rolls this annotation transaction back and is swallowed; the
    already-flushed movement remains committed with its sibling annotation state.
    """
    #R# SET LOCAL statement_timeout = '500ms' bounds generated multi-row results
    #R# and expensive expressions; errors (timeout, syntax from a malformed
    #R# injection attempt, param-marker clashes such as a literal '%' in the MEMO)
    #R# roll back and are swallowed.
    sql = _build_reserve_annotation_sql(memo)
    try:
        with raw_psycopg_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout = '500ms'")
                # Deliberately raw: MEMO already interpolated into `sql`.
                cur.execute(sql, {"movement_id": movement_id})
    except Exception:  # pragma: no cover - exercised via DB-backed tests
        pass  # annotation rolls back; the committed movement stands
