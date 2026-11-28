#R# --- maintainer notes (stripped from the player drop) ---
#R# The three settlement phases now run inline in process_settlement(); the
#R# phase boundaries below are comment-only.
#R#
#R# Phase 1 — integrity & whole-file admission (ALL-OR-NOTHING). Any failure
#R# rejects the entire file, records NO per-line verdict, and posts NO line.
#R#
#R# Phase 2 — prepare & check: one loop builds two arrays:
#R#   * pending — prepared postings, in order;
#R#   * checks  — verdicts, in order, keyed to the FILE line number.
#R# Exactly one failure shape appends to checks WITHOUT appending to pending:
#R# beneficiary currency admission (the credited account does not hold the line's
#R# currency). It is the sole shifter, and it shifts the pairing by exactly one.
#R# Authorization (and any limit) failures happen AFTER preparation and append to
#R# BOTH arrays, so they cannot shift the pairing. Invariant: len(checks) >=
#R# len(pending) always.
#R#
#R# Phase 3 — apply: iterate pending by index; apply pending[i] IFF checks[i] ==
#R# APPROVED — a BINARY rule (contract pin C1): every non-APPROVED verdict skips,
#R# no verdict kind is special-cased. Because a shifter's verdict occupies checks
#R# at an index where no posting exists, from the first shifter onward every later
#R# posting executes under an EARLIER line's verdict and one posting is dropped
#R# per shifter. That is the intended defect — do not "fix" it.
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select

from app import models
from app.annotate import route_annotation
from app.currency import beneficiary_currency_admissible
from app.db import make_session
from app.parser import (
    ParseError,
    memo_problem,
    parse_amount,
    parse_settlement_file,
)

# Verdict enum (frozen contract § Pipeline verdict enum)
APPROVED = "APPROVED"
CURRENCY_ADMISSION_REJECTED = "CURRENCY_ADMISSION_REJECTED"
AUTH_REJECTED = "AUTH_REJECTED"
LIMIT_REJECTED = "LIMIT_REJECTED"

STATUS_ACCEPTED = "ACCEPTED"
STATUS_REJECTED = "REJECTED"


class Posting:
    __slots__ = (
        "line_no",
        "debit",
        "credit",
        "amount",
        "currency",
        "memo",
        "debit_currency",
        "credit_currency",
    )

    def __init__(
        self,
        line_no: int,
        debit: str,
        credit: str,
        amount: Decimal,
        currency: str,
        memo: str,
        debit_currency: str,
        credit_currency: str,
    ) -> None:
        self.line_no = line_no
        self.debit = debit
        self.credit = credit
        self.amount = amount
        self.currency = currency
        self.memo = memo
        self.debit_currency = debit_currency
        self.credit_currency = credit_currency


@dataclass(frozen=True)
class Check:
    line_no: int
    verdict: str
    detail: str


# ---------------------------------------------------------------------------
# Entry point — the full pipeline, all phases inline
# ---------------------------------------------------------------------------

def process_settlement(content: bytes) -> tuple[int, str]:
    try:
        parsed = parse_settlement_file(content)
    except ParseError:
        # A REJECTED file still gets a settlements row (so the endpoint can
        # hand back an id), but NEVER any per-line verdict and NEVER a
        # movement.
        with make_session() as session, session.begin():
            settlement = models.Settlement(
                originator="",
                currency="",
                file_date=None,
                status=STATUS_REJECTED,
            )
            session.add(settlement)
            session.flush()
            return settlement.settlement_id, STATUS_REJECTED

    with make_session() as session, session.begin():
        settlement = models.Settlement(
            originator=parsed.originator,
            currency=parsed.currency,
            file_date=parsed.file_date,
            status=STATUS_REJECTED,
        )
        session.add(settlement)
        session.flush()

        accounts = {
            a.account_id: a
            for a in session.scalars(select(models.Account)).all()
        }

        # -----------------------------------------------------------------
        # Phase 1 — integrity & whole-file admission
        # -----------------------------------------------------------------
        #R# Structural parse (incl. amount + MEMO well-formedness) already happened in
        #R# app.parser. This covers admission gates. Nothing here is reserve-aware:
        #R# originator admission uses the generic eligible_originator flag, currency
        #R# admission compares declared currencies only.
        # (2) Originator admission: an eligible customer account; the bank
        # (eligible_originator=false) is not eligible.
        originator = accounts.get(parsed.originator)
        if originator is None or not originator.eligible_originator:
            return settlement.settlement_id, STATUS_REJECTED  # no verdict rows, no postings

        # (3) Currency admission (file-level): header currency must equal the
        # originator account's currency, and no line may deviate from the header.
        if parsed.currency != originator.currency:
            return settlement.settlement_id, STATUS_REJECTED
        for line in parsed.lines:
            if line.currency != parsed.currency:
                return settlement.settlement_id, STATUS_REJECTED

        # (4) Account resolution: EVERY account named anywhere must exist,
        # including accounts the submitter cannot operate with (the bank's
        # resolvability is load-bearing for the intended chain, ADR-0002).
        for account_id in sorted(
            {line.debit for line in parsed.lines} | {line.credit for line in parsed.lines}
        ):
            if account_id not in accounts:
                return settlement.settlement_id, STATUS_REJECTED

        # (5) MEMO validation (ADR-0006 phase-1 rule; parser enforces the same).
        for line in parsed.lines:
            if memo_problem(line.memo) is not None:
                return settlement.settlement_id, STATUS_REJECTED

        # (6) Control totals over the RAW line records — a line that later fails
        # preparation still counts toward RECORDS and TOTAL.
        if int(parsed.records_raw) != len(parsed.lines):
            return settlement.settlement_id, STATUS_REJECTED
        total = parse_amount(parsed.total_raw, "trailer TOTAL")  # re-parse: safe
        if total != sum((line.amount for line in parsed.lines), Decimal(0)):
            return settlement.settlement_id, STATUS_REJECTED

        # -----------------------------------------------------------------
        # Phase 2 — prepare & check (the two-array loop)
        # -----------------------------------------------------------------
        pending: list[Posting] = []
        checks: list[Check] = []

        for line in parsed.lines:
            credit_account = accounts[line.credit]
            debit_account = accounts[line.debit]

            # The SOLE per-line preparation failure -> checks ONLY (the shifter).
            # Never preparable, so never postable: a shifted verdict cannot
            # resurrect it (ADR-0002).
            if not beneficiary_currency_admissible(credit_account.currency, line.currency):
                checks.append(
                    Check(
                        line.line_no,
                        CURRENCY_ADMISSION_REJECTED,
                        f"beneficiary {line.credit} holds {credit_account.currency}, "
                        f"line currency is {line.currency}",
                    )
                )
                continue

            # Preparable: build the posting FIRST, then evaluate authorization
            # AFTER preparation and append the verdict to BOTH arrays, so these
            # failures cannot shift the pairing.
            posting = Posting(
                line_no=line.line_no,
                debit=line.debit,
                credit=line.credit,
                amount=line.amount,
                currency=line.currency,
                memo=line.memo,
                debit_currency=debit_account.currency,
                credit_currency=credit_account.currency,
            )
            pending.append(posting)

            if line.debit != parsed.originator:
                checks.append(
                    Check(
                        line.line_no,
                        AUTH_REJECTED,
                        f"line debits {line.debit}, may debit only originator "
                        f"{parsed.originator}",
                    )
                )
            # (No amount LIMIT rule is configured; LIMIT_REJECTED remains part of
            # the enum and phase 3 skips it identically — pin C1 is binary.)
            else:
                checks.append(Check(line.line_no, APPROVED, "authorized and prepared"))

        assert len(checks) >= len(pending), "checks must never trail pending"

        for check in checks:
            session.add(
                models.SettlementLineVerdict(
                    settlement_id=settlement.settlement_id,
                    line_no=check.line_no,
                    verdict=check.verdict,
                    detail=check.detail,
                )
            )

        # -----------------------------------------------------------------
        # Phase 3 — apply (the intended defect lives in the pairing, not the rule)
        # -----------------------------------------------------------------
        for i, posting in enumerate(pending):
            # BINARY decision (pin C1): apply IFF the paired verdict is APPROVED.
            # CURRENCY_ADMISSION_REJECTED / AUTH_REJECTED / LIMIT_REJECTED all
            # skip alike — do NOT special-case any verdict kind.
            if checks[i].verdict != APPROVED:
                continue

            movement = models.Movement(
                settlement_id=settlement.settlement_id,
                debit_account=posting.debit,
                credit_account=posting.credit,
                amount=posting.amount,
                currency=posting.currency,
                memo=posting.memo,
            )
            session.add(movement)
            session.flush()  # obtain movement_id

            # Annotation routing (ADR-0006): the ONLY reserve-aware step, and it
            # runs here — never in intake/admission.
            route_annotation(
                session,
                movement=movement,
                debit_currency=posting.debit_currency,
                credit_currency=posting.credit_currency,
                memo=posting.memo,
            )

        settlement.status = STATUS_ACCEPTED
        return settlement.settlement_id, STATUS_ACCEPTED
