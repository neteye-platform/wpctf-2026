"""Portal read-endpoint tests: reads.py (decoy search + settlement list).

DB-gated like the rest of the ledger lane: uses the conftest fixtures and
SKIPS cleanly when LEDGER_TEST_DATABASE_URL is absent/unreachable.

Covers the feature-plan verification list: the search endpoint is
parameterized (tautology probes return nothing, results equal an
independent bound-parameter ILIKE baseline), the settlement list has the
contract shape and clamped limit, and the existing detail route keeps
precedence over the new list route.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("fastapi")

MOVEMENT_KEYS = {
    "movement_id",
    "settlement_id",
    "debit_account",
    "credit_account",
    "amount",
    "currency",
    "memo",
    "created_at",
}
SETTLEMENT_KEYS = {
    "settlement_id",
    "originator",
    "currency",
    "file_date",
    "submitted_at",
    "status",
}

SEED_MOVEMENTS = [
    # (debit, credit, amount, currency, memo)
    ("TEAM-ACCT", "LIBERTY-USD", "10.00", "USD", "invoice 9001"),
    ("TEAM-ACCT", "ACME-EUR", "20.00", "EUR", "quarterly % rebate"),
    ("ACME-EUR", "LIBERTY-USD", "30.00", "USD", "john's gift card"),
    ("TEAM-ACCT", "LIBERTY-USD", "40.00", "USD", "QUACK inflation watch"),
]


def seed_movements(db, rows=SEED_MOVEMENTS) -> list[int]:
    return [
        db.execute(
            "INSERT INTO ledger.movements (settlement_id, debit_account, "
            "credit_account, amount, currency, memo) "
            "VALUES (NULL, %s, %s, %s, %s, %s) RETURNING movement_id",
            (debit, credit, amt, cur, memo),
        ).fetchone()[0]
        for debit, credit, amt, cur, memo in rows
    ]


def seed_settlement(db, *, submitted_at: datetime, originator="TEAM-ACCT",
                    currency="USD", file_date="2026-10-12",
                    status="ACCEPTED") -> int:
    return db.execute(
        "INSERT INTO ledger.settlements (originator, currency, file_date, "
        "submitted_at, status) VALUES (%s, %s, %s, %s, %s) "
        "RETURNING settlement_id",
        (originator, currency, file_date, submitted_at, status),
    ).fetchone()[0]


def baseline_ilike_ids(db, q: str) -> list[int]:
    """Independent ground truth for the memo search: pattern %q% passed as
    ONE bound parameter, ordered like the endpoint."""
    return [
        r[0]
        for r in db.execute(
            "SELECT movement_id FROM ledger.movements "
            "WHERE memo ILIKE %s ORDER BY movement_id",
            (f"%{q}%",),
        ).fetchall()
    ]


def search(client, **params):
    resp = client.get("/v1/transactions/search", params=params)
    assert resp.status_code == 200, (params, resp.text)
    return resp


# ---------------------------------------------------------------------------
# movement search: shape + filters
# ---------------------------------------------------------------------------

def test_search_returns_movement_shape_newest_id_order(client, db):
    ids = seed_movements(db)
    body = search(client).json()
    assert [m["movement_id"] for m in body] == sorted(ids)
    assert all(set(m) == MOVEMENT_KEYS for m in body)
    # amount is stringified decimal, same as /v1/accounts/{id}/transactions
    assert body[0]["amount"] == "10.0000"


def test_search_filters_by_account_and_currency(client, db):
    seed_movements(db)
    acme = search(client, account="ACME-EUR").json()
    assert {(m["debit_account"], m["credit_account"]) for m in acme} == {
        ("TEAM-ACCT", "ACME-EUR"), ("ACME-EUR", "LIBERTY-USD")
    }
    eur = search(client, currency="EUR").json()
    assert [m["currency"] for m in eur] == ["EUR"]


def test_search_limit_clamped(client, db):
    seed_movements(db)
    assert len(search(client, limit=0).json()) == 1        # floor 1
    assert len(search(client, limit=2).json()) == 2
    big = search(client, limit=10 ** 6).json()             # ceiling 200
    assert len(big) == 4


# ---------------------------------------------------------------------------
# movement search: injection safety (the decoy must be provably safe)
# ---------------------------------------------------------------------------

INJECTION_PROBES = [
    "' OR '1'='1",       # classic tautology: must match nothing
    "'",                 # unbalanced quote: must not error
    "%",                 # wildcard passthrough (ILIKE semantics baseline)
    "_",
    "%27",               # literal percent-encoded text, not decoded by http
    "); DROP TABLE ledger.movements; --",
]


@pytest.mark.parametrize("q", INJECTION_PROBES)
def test_search_memo_probes_match_ilike_baseline(client, db, q):
    seed_movements(db)
    body = search(client, q=q).json()
    # Literal-substring (ILIKE) semantics: the endpoint agrees with a
    # bound-parameter baseline on every probe, and the tautology-style
    # probes legitimately match no seeded memo.
    assert [m["movement_id"] for m in body] == baseline_ilike_ids(db, q)
    # table still alive after every probe
    assert db.execute(
        "SELECT count(*) FROM ledger.movements").fetchone()[0] == 4


@pytest.mark.parametrize("q", ["'", "%", "QUACK", "invoice", "% rebate"])
def test_search_memo_matches_baseline_for_plain_and_meta_chars(client, db, q):
    seed_movements(db)
    assert [m["movement_id"] for m in search(client, q=q).json()] == \
        baseline_ilike_ids(db, q)


@pytest.mark.parametrize(
    "account",
    ["'; DROP TABLE ledger.movements; --", "' OR '1'='1"],
)
def test_search_account_probes_are_bound_parameters(client, db, account):
    seed_movements(db)
    assert search(client, account=account).json() == []
    assert db.execute(
        "SELECT count(*) FROM ledger.movements").fetchone()[0] == 4


def test_search_tautology_never_bypasses(client, db):
    seed_movements(db)
    all_rows = search(client).json()
    assert len(all_rows) == 4
    taut = search(client, q="' OR '1'='1").json()
    assert taut == []          # not "all rows" — literal-substring semantics
    taut_acct = search(client, account="x' OR '1'='1' --").json()
    assert taut_acct == []


def test_search_returns_unsafe_text_as_json_data_only(client, db):
    seed_movements(db)
    payload = "<script>alert(1)</script>"
    db.execute(
        "INSERT INTO ledger.movements (settlement_id, debit_account, "
        "credit_account, amount, currency, memo) "
        "VALUES (NULL, 'TEAM-ACCT', 'LIBERTY-USD', 1.00, 'USD', %s)",
        (payload,),
    )
    resp = search(client, q="<script>")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    body = resp.json()
    assert [m["memo"] for m in body] == [payload]  # data, never markup


# ---------------------------------------------------------------------------
# settlement list: shape, newest-first, clamping, route precedence
# ---------------------------------------------------------------------------

def test_settlements_list_shape_newest_first(client, db):
    base = datetime(2026, 10, 12, 12, 0, 0, tzinfo=timezone.utc)
    old = seed_settlement(db, submitted_at=base - timedelta(days=2))
    new = seed_settlement(db, submitted_at=base, originator="ACME-EUR",
                          currency="EUR")
    mid = seed_settlement(db, submitted_at=base - timedelta(days=1))

    resp = client.get("/v1/settlements")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert isinstance(body, list) and len(body) == 3
    assert all(set(s) == SETTLEMENT_KEYS for s in body)
    assert [s["settlement_id"] for s in body] == [new, mid, old]
    # submitted_at is ISO-8601 text; metadata only, no movement data
    datetime.fromisoformat(body[0]["submitted_at"])
    assert "lines" not in body[0]


def test_settlements_list_limit_clamped(client, db):
    base = datetime(2026, 10, 12, 12, 0, 0, tzinfo=timezone.utc)
    for i in range(4):
        seed_settlement(db, submitted_at=base - timedelta(hours=i))
    assert len(client.get("/v1/settlements?limit=0").json()) == 1
    assert len(client.get("/v1/settlements?limit=2").json()) == 2
    assert len(client.get("/v1/settlements?limit=99999").json()) == 4


def test_settlement_detail_route_keeps_precedence(client, db):
    base = datetime(2026, 10, 12, 12, 0, 0, tzinfo=timezone.utc)
    sid = seed_settlement(db, submitted_at=base)
    detail = client.get(f"/v1/settlements/{sid}")
    assert detail.status_code == 200, detail.text
    assert "lines" in detail.json()          # detail projection, not the list
    assert client.get("/v1/settlements/999999999").status_code == 404
    listing = client.get("/v1/settlements")
    assert listing.status_code == 200
    assert [s["settlement_id"] for s in listing.json()] == [sid]
