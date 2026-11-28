"""Ledger service HTTP surface.

All routes live under /v1 and are reached via the Caddy app origin
(app.ctf.quack/v1/* -> ledger:8001). The ledger port itself stays private, so
no CORS/auth here: Caddy is the sole boundary and settlement intake is
unauthenticated by design.

Public reads render MEMO through JSON (escaped text) — never HTML.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from sqlalchemy import select, text as sa_text
from sqlalchemy.orm import Session

from app import models
from app.db import make_session
from app.pipeline import process_settlement
from app.reads import router as reads_router
from app.ui import router as ui_router

# The format doc ships as a plain static asset, loaded once at startup.
SETTLEMENT_FORMAT_DOC = (
    Path(__file__).parent / "static" / "settlement-format.txt"
).read_text(encoding="utf-8")

app = FastAPI(
    title="QuackBank Ledger",
    version="1.0",
    docs_url=None,   # keep the pinned route surface the whole surface
    redoc_url=None,
    openapi_url=None,
)

print("ledger running", flush=True)


def get_session():
    session = make_session()
    try:
        yield session
    finally:
        session.close()


@app.post("/v1/settlements")
def create_settlement(file: UploadFile = File(...)) -> dict:
    """Anonymous settlement intake (multipart field name: ``file``)."""
    content = file.file.read()
    settlement_id, status = process_settlement(content)
    return {"settlement_id": settlement_id, "status": status}


@app.get("/v1/settlements/{settlement_id}")
def get_settlement(
    settlement_id: int, session: Session = Depends(get_session)
) -> dict:
    """Status + per-line verdicts (the ``checks`` projection — NOT ground
    truth; ground truth is the public transaction record)."""
    settlement = session.get(models.Settlement, settlement_id)
    if settlement is None:
        raise HTTPException(status_code=404, detail="unknown settlement")
    verdicts = session.scalars(
        select(models.SettlementLineVerdict)
        .where(models.SettlementLineVerdict.settlement_id == settlement_id)
        .order_by(models.SettlementLineVerdict.line_no)
    ).all()
    return {
        "settlement_id": settlement.settlement_id,
        "originator": settlement.originator,
        "currency": settlement.currency,
        "file_date": settlement.file_date,
        "submitted_at": settlement.submitted_at.isoformat(),
        "status": settlement.status,
        "lines": [
            {
                "line_no": v.line_no,
                "verdict": v.verdict,
                "detail": v.detail,
            }
            for v in verdicts
        ],
    }


@app.get("/v1/accounts")
def list_accounts(session: Session = Depends(get_session)) -> list[dict]:
    """Account directory: lets players discover account currencies."""
    accounts = session.scalars(
        select(models.Account).order_by(models.Account.account_id)
    ).all()
    return [
        {"account_id": a.account_id, "currency": a.currency} for a in accounts
    ]


@app.get("/v1/accounts/{account_id}")
def get_account(
    account_id: str, session: Session = Depends(get_session)
) -> dict:
    account = session.get(models.Account, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="unknown account")
    return {
        "account_id": account.account_id,
        "currency": account.currency,
        "display_name": account.display_name,
    }


@app.get("/v1/accounts/{account_id}/transactions")
def account_transactions(
    account_id: str, session: Session = Depends(get_session)
) -> list[dict]:
    """PUBLIC per-account movement history — ground truth, unauthenticated.
    MEMO is returned as JSON string data (escaped); never rendered as HTML."""
    if session.get(models.Account, account_id) is None:
        raise HTTPException(status_code=404, detail="unknown account")
    movements = session.scalars(
        select(models.Movement)
        .where(
            (models.Movement.debit_account == account_id)
            | (models.Movement.credit_account == account_id)
        )
        .order_by(models.Movement.movement_id)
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


@app.get("/v1/docs", response_class=PlainTextResponse)
def docs() -> str:
    """In-app settlement file-format documentation."""
    return SETTLEMENT_FORMAT_DOC


@app.get("/v1/health")
def health(session: Session = Depends(get_session)) -> dict:
    """Non-mutating liveness."""
    session.execute(sa_text("SELECT 1"))
    return {"status": "ok", "service": "ledger"}


# Portal reads first (adds /v1/settlements list + /v1/transactions/search;
# the existing /v1/settlements/{id} route keeps precedence — the path
# param is a required segment, and Starlette matches by full path).
app.include_router(reads_router)
app.include_router(ui_router)


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8001)
