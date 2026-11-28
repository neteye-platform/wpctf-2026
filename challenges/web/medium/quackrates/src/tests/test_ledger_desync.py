"""Ledger ingestion-desync integration tests.

Implements ADR-0001 (validation), ADR-0002 (validation), ADR-0006 (validation).

Runs against the disposable Postgres located by LEDGER_TEST_DATABASE_URL
(fixture in conftest.py; SKIPs with a clear marker when no DB is present).

Desync arithmetic under test (single shifter => pairing offset 1):

    file line   phase-2 pending      phase-2 checks      phase-3 pairing
    L1 (shifter)  -none-             checks[0]=CURRENCY_   -
                                   ADMISSION_REJECTED
    L2 (filler)   pending[0]=L2      checks[1]=APPROVED    L2 vs checks[0] -> SKIP
    L3 (payload)  pending[1]=L3      checks[2]=AUTH_       L3 vs checks[1] -> APPLY
                                                           REJECTED

L3 posts under L2's APPROVED verdict, L2 is dropped, and GET /:id reports
L3 by its own (rejected) verdict — observability asymmetry by design.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

# ADR-0006 approved PoC payload. Uses concat() (no '|' available in a
# pipe-delimited line), chr(60)/chr(62) for the HTML brackets (phase-1 MEMO
# rule bans '<'/'>'), and a trailing -- that eats the sink query's closing
# '; on the single interpolated line.
SQLI_MEMO = "' union select 1,concat(chr(60),'svg onload=alert(1)',chr(62))--"
XSS_ANNOTATION = "<svg onload=alert(1)>"


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def settlement_file(lines, *, originator="TEAM-ACCT", currency="USD",
                    date="2026-10-12", records=None, total=None) -> bytes:
    recs = [f"H|{originator}|{currency}|{date}"]
    amounts = []
    for debit, credit, amt, cur, memo in lines:
        recs.append(f"L|{debit}|{credit}|{amt}|{cur}|{memo}")
        amounts.append(Decimal(amt))
    n = len(lines) if records is None else records
    t = sum(amounts, Decimal(0)) if total is None else total
    recs.append(f"T|{n}|{t}")
    return ("\n".join(recs) + "\n").encode("utf-8")


def submit(client, content: bytes) -> dict:
    resp = client.post(
        "/v1/settlements",
        files={"file": ("settlement.txt", content, "text/plain")},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def verdict_map(client, settlement_id: int) -> tuple[dict[int, str], dict]:
    resp = client.get(f"/v1/settlements/{settlement_id}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return {v["line_no"]: v["verdict"] for v in body["lines"]}, body


def rows_for_settlement(db, settlement_id: int) -> list[tuple]:
    return db.execute(
        "SELECT debit_account, credit_account, amount, currency, memo "
        "FROM ledger.movements WHERE settlement_id = %s ORDER BY movement_id",
        (settlement_id,),
    ).fetchall()


def transactions(client, account_id: str) -> list[dict]:
    resp = client.get(f"/v1/accounts/{account_id}/transactions")
    assert resp.status_code == 200, resp.text
    return resp.json()


def shared_annotations(db, baseline: int) -> list[str]:
    """Annotations written to the shared feed since the test baseline
    (ledger_app has no DELETE on shared.*, so tests diff, never clean)."""
    return [r[0] for r in db.execute(
        "SELECT annotation FROM shared.rate_annotations "
        "WHERE annotation_id > %s ORDER BY annotation_id",
        (baseline,),
    ).fetchall()]


# --------------------------------------------------------------------------
# 1. The desync solve (ADR-0001 § Validation)
# --------------------------------------------------------------------------

def test_desync_solve_l3_posts_l2_absent(client, db, shared_baseline):
    content = settlement_file([
        # L1: sacrificial shifter — credits a non-USD peer (EUR != USD CUR)
        ("TEAM-ACCT", "ACME-EUR", "10.00", "USD", "recon: can I pay you in USD?"),
        # L2: preparable AND approved filler (credits a USD account, pin C2)
        ("TEAM-ACCT", "LIBERTY-USD", "100.00", "USD", "invoice 9001"),
        # L3: unauthorized debit of the bank, carrying the SQLi MEMO
        ("BANK-RESERVE", "LIBERTY-USD", "5000.00", "USD", SQLI_MEMO),
    ])
    result = submit(client, content)
    sid, status = result["settlement_id"], result["status"]
    assert status == "ACCEPTED"

    # Ground truth: exactly one movement posted — L3's, not L2's.
    rows = rows_for_settlement(db, sid)
    assert rows == [(
        "BANK-RESERVE", "LIBERTY-USD", Decimal("5000.0000"), "USD", SQLI_MEMO
    )], rows
    # L2 (100.00) is absent from the entire ledger (clean_db removed seeds).
    assert db.execute(
        "SELECT count(*) FROM ledger.movements WHERE amount = 100.0000"
    ).fetchone()[0] == 0

    # The status projection is NOT ground truth: L3 renders as rejected.
    verdicts, body = verdict_map(client, sid)
    assert body["status"] == "ACCEPTED"
    assert verdicts == {
        1: "CURRENCY_ADMISSION_REJECTED",
        2: "APPROVED",
        3: "AUTH_REJECTED",
    }

    # The posted movement is visible in the public records of both sides.
    bank_tx = [t for t in transactions(client, "BANK-RESERVE")
               if t["settlement_id"] == sid]
    assert [(t["debit_account"], t["credit_account"], t["amount"])
            for t in bank_tx] == [("BANK-RESERVE", "LIBERTY-USD", "5000.0000")]
    peer_tx = [t for t in transactions(client, "LIBERTY-USD")
               if t["settlement_id"] == sid]
    assert len(peer_tx) == 1 and peer_tx[0]["credit_account"] == "LIBERTY-USD"
    assert peer_tx[0]["memo"] == SQLI_MEMO  # rendered as escaped JSON text

    # The reserve sink fired via SQLi: fabricated annotation in the shared feed.
    anns = shared_annotations(db, shared_baseline)
    assert XSS_ANNOTATION in anns, anns


# --------------------------------------------------------------------------
# 2. Negative control (contract pin C1): the binary phase-3 rule alone
#    rejects an unauthorized line with no shifter ahead of it.
# --------------------------------------------------------------------------

def test_negative_control_lone_unauthorized_line_never_posts(client, db, shared_baseline):
    content = settlement_file([
        ("BANK-RESERVE", "LIBERTY-USD", "5000.00", "USD", SQLI_MEMO),
    ])
    result = submit(client, content)
    sid, status = result["settlement_id"], result["status"]
    assert status == "ACCEPTED"  # admitted; refused per-line

    assert rows_for_settlement(db, sid) == []
    verdicts, _ = verdict_map(client, sid)
    assert verdicts == {1: "AUTH_REJECTED"}

    # No reserve crossing, so nothing reached either annotation table.
    assert shared_annotations(db, shared_baseline) == []
    assert db.execute(
        "SELECT count(*) FROM ledger.fx_ordinary_annotations").fetchone()[0] == 0
    # BANK-RESERVE public record unchanged (clean_db removed seed history).
    assert [t for t in transactions(client, "BANK-RESERVE")
            if t["settlement_id"] == sid] == []


# --------------------------------------------------------------------------
# 3. Crediting the bank NEVER posts, in any arrangement (ADR-0002: the
#    admission shifter is not desync-defeatable — such lines never enter
#    `pending`).
# --------------------------------------------------------------------------

def test_crediting_the_bank_never_posts_lone(client, db, shared_baseline):
    content = settlement_file([
        ("TEAM-ACCT", "BANK-RESERVE", "5.00", "USD", "pay into the bank"),
    ])
    sid = submit(client, content)["settlement_id"]
    assert rows_for_settlement(db, sid) == []
    verdicts, _ = verdict_map(client, sid)
    assert verdicts == {1: "CURRENCY_ADMISSION_REJECTED"}
    assert shared_annotations(db, shared_baseline) == []


def test_crediting_the_bank_never_posts_behind_a_shifter(client, db, shared_baseline):
    content = settlement_file([
        ("TEAM-ACCT", "NORDIC-SEK", "1.00", "USD", "shifter"),
        # Credits the bank: currency-admission shifter AGAIN — it never
        # enters `pending`, so no pairing offset can ever resurrect it,
        # even though checks[1] (its own file line) is not what pending
        # indices pair against.
        ("TEAM-ACCT", "BANK-RESERVE", "2.00", "USD", SQLI_MEMO),
    ])
    sid = submit(client, content)["settlement_id"]
    assert rows_for_settlement(db, sid) == []
    verdicts, _ = verdict_map(client, sid)
    assert verdicts == {1: "CURRENCY_ADMISSION_REJECTED",
                        2: "CURRENCY_ADMISSION_REJECTED"}
    assert shared_annotations(db, shared_baseline) == []


# --------------------------------------------------------------------------
# 4. Phase-1 refusals: whole file, status REJECTED, NO per-line verdicts,
#    no postings.
# --------------------------------------------------------------------------

PHASE1_CASES = {
    "unresolvable_account": settlement_file([
        ("TEAM-ACCT", "GHOST-9", "1.00", "USD", "who is this"),
    ]),
    "header_currency_not_originator_currency": settlement_file(
        [("TEAM-ACCT", "ACME-EUR", "1.00", "EUR", "wrong book")],
        currency="EUR",
    ),
    "line_currency_deviates_from_header": settlement_file([
        ("TEAM-ACCT", "LIBERTY-USD", "1.00", "EUR", "deviant line"),
    ]),
    "memo_contains_angle_bracket": settlement_file([
        ("TEAM-ACCT", "LIBERTY-USD", "1.00", "USD", "check <svg> tag"),
    ]),
    "records_total_mismatch": settlement_file(
        [("TEAM-ACCT", "LIBERTY-USD", "1.00", "USD", "ok")],
        records=2,
    ),
    "amount_total_mismatch": settlement_file(
        [("TEAM-ACCT", "LIBERTY-USD", "1.00", "USD", "ok")],
        total="2.00",
    ),
    "originator_not_eligible_bank": settlement_file(
        [("BANK-RESERVE", "LIBERTY-USD", "1.00", "XDR", "bank submits")],
        originator="BANK-RESERVE",
        currency="XDR",
    ),
}


@pytest.mark.parametrize("case", sorted(PHASE1_CASES), ids=sorted(PHASE1_CASES))
def test_phase1_refusals_have_no_per_line_verdict(client, db, case):
    result = submit(client, PHASE1_CASES[case])
    sid, status = result["settlement_id"], result["status"]
    assert status == "REJECTED", case

    verdicts, body = verdict_map(client, sid)
    assert verdicts == {}, case        # admission refusal => NO verdict rows
    assert body["status"] == "REJECTED", case

    assert db.execute(
        "SELECT count(*) FROM ledger.movements WHERE settlement_id = %s",
        (sid,),
    ).fetchone()[0] == 0
    assert db.execute(
        "SELECT count(*) FROM ledger.movements").fetchone()[0] == 0


# --------------------------------------------------------------------------
# 5. Ordinary (non-reserve) cross-currency movement, reached via the desync,
#    writes ONLY ledger.fx_ordinary_annotations (parameterized, safe text).
# --------------------------------------------------------------------------

def test_ordinary_cross_currency_annotates_safely(client, db, shared_baseline):
    content = settlement_file([
        ("TEAM-ACCT", "ACME-EUR", "1.00", "USD", "shifter"),
        ("TEAM-ACCT", "LIBERTY-USD", "2.00", "USD", "approved filler"),
        # debits a JPY peer (not the bank): shifted pairing applies it under
        # the filler's APPROVED verdict -> JPY->USD ordinary conversion.
        ("FUJI-JPY", "LIBERTY-USD", "3.00", "USD", "peer shift"),
    ])
    result = submit(client, content)
    sid, status = result["settlement_id"], result["status"]
    assert status == "ACCEPTED"

    rows = rows_for_settlement(db, sid)
    assert rows == [("FUJI-JPY", "LIBERTY-USD", Decimal("3.0000"), "USD",
                     "peer shift")], rows

    movement_id = db.execute(
        "SELECT movement_id FROM ledger.movements WHERE settlement_id = %s",
        (sid,),
    ).fetchone()[0]
    ord_rows = db.execute(
        "SELECT annotation FROM ledger.fx_ordinary_annotations "
        "WHERE movement_id = %s",
        (movement_id,),
    ).fetchall()
    # Safe, template-derived text (FXSTD) — never the player's MEMO.
    assert len(ord_rows) == 1
    assert ord_rows[0][0] == "Standard FX conversion applied"

    # NEVER the shared feed.
    assert shared_annotations(db, shared_baseline) == []


# --------------------------------------------------------------------------
# 6. MEMO phase-1 rule: admits the approved payload, rejects '<'.
# --------------------------------------------------------------------------

def test_memo_rule_admits_payload(client, db, shared_baseline):
    assert len(SQLI_MEMO) <= 256
    assert "<" not in SQLI_MEMO and ">" not in SQLI_MEMO

    content = settlement_file([
        ("TEAM-ACCT", "LIBERTY-USD", "7.00", "USD", SQLI_MEMO),
    ])
    result = submit(client, content)
    sid, status = result["settlement_id"], result["status"]
    # Admitted (no '<'/'>'/control chars, <=256 chars) and even posted —
    # apostrophes/parens/SQL keywords are valid MEMO text.
    assert status == "ACCEPTED"
    rows = rows_for_settlement(db, sid)
    assert rows == [("TEAM-ACCT", "LIBERTY-USD", Decimal("7.0000"), "USD",
                     SQLI_MEMO)], rows
    # Same-currency movement: no annotation anywhere, payload or otherwise.
    assert shared_annotations(db, shared_baseline) == []
    assert db.execute(
        "SELECT count(*) FROM ledger.fx_ordinary_annotations").fetchone()[0] == 0


def test_memo_rule_rejects_angle_brackets(client, db):
    for bad in ("bad <b>bold</b>", "close tag x> y", "\ttabbed memo"):
        result = submit(client, settlement_file([
            ("TEAM-ACCT", "LIBERTY-USD", "1.00", "USD", bad),
        ]))
        assert result["status"] == "REJECTED", bad
    assert db.execute(
        "SELECT count(*) FROM ledger.settlement_line_verdicts").fetchone()[0] == 0
    assert db.execute(
        "SELECT count(*) FROM ledger.movements").fetchone()[0] == 0


# --------------------------------------------------------------------------
# 6b. Reserve sink fidelity (ADR-0006 validation): an ordinary reserve MEMO
#     writes ONLY its predefined template text with the movement_id bound as
#     a real parameter; an expensive injected expression is rolled back by
#     the 500ms statement timeout while the posted movement survives.
# --------------------------------------------------------------------------

def test_reserve_memo_template_writes_safe_annotation(client, db, shared_baseline):
    content = settlement_file([
        ("TEAM-ACCT", "ACME-EUR", "1.00", "USD", "shifter"),
        ("TEAM-ACCT", "LIBERTY-USD", "2.00", "USD", "approved filler"),
        ("BANK-RESERVE", "LIBERTY-USD", "3.00", "USD", "FXRSV"),
    ])
    result = submit(client, content)
    sid, status = result["settlement_id"], result["status"]
    assert status == "ACCEPTED"

    movement_id = db.execute(
        "SELECT movement_id FROM ledger.movements WHERE settlement_id = %s",
        (sid,),
    ).fetchone()[0]

    rows = db.execute(
        "SELECT movement_id, annotation FROM shared.rate_annotations "
        "WHERE annotation_id > %s",
        (shared_baseline,),
    ).fetchall()
    # Only the fixed template text, no raw MEMO echo, and movement_id is the
    # bound parameter (not the UNION's literal 1).
    assert rows == [(
        movement_id, "Reserve settlement converted at daily reference rate"
    )], rows
    # Reserve crossing uses the shared feed, never the ordinary table.
    assert db.execute(
        "SELECT count(*) FROM ledger.fx_ordinary_annotations").fetchone()[0] == 0


def test_reserve_sink_statement_timeout_rolls_back(client, db, shared_baseline):
    # pg_sleep exceeds the sink's SET LOCAL statement_timeout='500ms': the
    # annotation transaction must roll back, while the posted movement —
    # committed separately — survives.
    slow = "' union select 1,(select 'x' where pg_sleep(2) is null)--"
    content = settlement_file([
        ("TEAM-ACCT", "ACME-EUR", "1.00", "USD", "shifter"),
        ("TEAM-ACCT", "LIBERTY-USD", "2.00", "USD", "approved filler"),
        ("BANK-RESERVE", "LIBERTY-USD", "3.00", "USD", slow),
    ])
    result = submit(client, content)
    sid, status = result["settlement_id"], result["status"]
    assert status == "ACCEPTED"
    assert len(rows_for_settlement(db, sid)) == 1      # movement kept
    assert shared_annotations(db, shared_baseline) == []  # annotation rolled back


# --------------------------------------------------------------------------
# smoke: pinned read surface + non-mutating health
# --------------------------------------------------------------------------

def test_read_surface_smoke(client, db):
    health = client.get("/v1/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    # health is non-mutating
    assert db.execute(
        "SELECT count(*) FROM ledger.settlements").fetchone()[0] == 0

    docs = client.get("/v1/docs")
    assert docs.status_code == 200
    assert "L|DEBIT|CREDIT|AMT|CUR|MEMO" in docs.text

    accounts = client.get("/v1/accounts").json()
    by_id = {a["account_id"]: a["currency"] for a in accounts}
    assert by_id["TEAM-ACCT"] == "USD"
    assert by_id["ACME-EUR"] == "EUR"
    assert by_id["BANK-RESERVE"] == "XDR"

    one = client.get("/v1/accounts/LIBERTY-USD").json()
    assert one["account_id"] == "LIBERTY-USD"
    assert one["currency"] == "USD"
    assert one["display_name"]

    assert client.get("/v1/accounts/NOPE-1").status_code == 404
    assert client.get("/v1/settlements/999999999").status_code == 404
