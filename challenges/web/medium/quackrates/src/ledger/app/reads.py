"""Portal read endpoints: settlement history and the movement search.

Both routes project records the ledger service already publishes
(settlement headers and posted movements), arranged for the portal views.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.db import make_session

router = APIRouter()


def get_session():
    # Same dependency as app.main.get_session, defined locally so this
    # module never imports app.main (main imports this router: that would
    # be a cycle).
    session = make_session()
    try:
        yield session
    finally:
        session.close()


def _clamped(limit: int) -> int:
    # Contract: page sizes stay inside 1..200 whatever the caller asks for.
    return max(1, min(200, limit))


@router.get("/v1/settlements")
def list_settlements(
    limit: int = 100, session: Session = Depends(get_session)
) -> list[dict]:
    """Recent settlement files, newest first. Metadata only — the per-file
    detail lives at ``/v1/settlements/{settlement_id}``."""
    settlements = session.scalars(
        select(models.Settlement)
        .order_by(models.Settlement.submitted_at.desc())
        .limit(_clamped(limit))
    ).all()
    return [
        {
            "settlement_id": s.settlement_id,
            "originator": s.originator,
            "currency": s.currency,
            "file_date": s.file_date,
            "submitted_at": s.submitted_at.isoformat(),
            "status": s.status,
        }
        for s in settlements
    ]


@router.get("/v1/transactions/search")
def search_transactions(
    account: Optional[str] = None,
    q: Optional[str] = None,
    currency: Optional[str] = None,
    limit: int = 100,
    session: Session = Depends(get_session),
) -> list[dict]:
    """Filter the posted movement record by account, currency, or a memo
    substring. Same rows as the per-account history, re-shaped by query."""
    stmt = select(models.Movement)
    if account:
        stmt = stmt.where(
            (models.Movement.debit_account == account)
            | (models.Movement.credit_account == account)
        )
    if currency:
        stmt = stmt.where(models.Movement.currency == currency)
    if q:
        # The whole ILIKE pattern (wildcards included) is ONE bound
        # parameter; no fragment of user input ever becomes SQL text.
        stmt = stmt.where(models.Movement.memo.ilike(f"%{q}%"))
    movements = session.scalars(
        stmt.order_by(models.Movement.movement_id).limit(_clamped(limit))
    ).all()
    return [
        {
            "movement_id": m.movement_id,
            "settlement_id": m.settlement_id,
            "debit_account": m.debit_account,
            "credit_account": m.credit_account,
            "amount": str(m.amount),
            "currency": m.currency,
            "memo": m.memo,
            "created_at": m.created_at.isoformat(),
        }
        for m in movements
    ]
