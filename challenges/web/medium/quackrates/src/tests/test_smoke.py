"""Live happy-path smoke tests — the green baseline for the deployment.

Where ``test_integration.py`` asserts the NEGATIVE controls (what must be
rejected), this module asserts each service's happy path still WORKS:

  1. test_ledger_happy_path          ledger health, account directory, and a
       CLEAN all-approved settlement accepted end-to-end into the public
       transaction record (no defect triggered — benign memos, all lines
       originator-debited, currency-admissible beneficiaries).
  2. test_keycloak_token_mint        OIDC discovery + JWKS live, and the
       provisioning DPoP handoff (offline token + bound key) still mints a
       working DPoP access token whose cnf.jkt binds the handoff key.
  3. test_resource_server_rates_and_flag
       the minted token + key read /rates on the app origin and pull the
       flag JPEG on the flag origin (presence/content only — never the value).
  4. test_quackrates_desk_and_feed   desk page, its JS, and the JSON feed.
  5. test_all_services_running       supervisord reports every program
       RUNNING (in-container only; skips when supervisorctl is absent).

Every network test skips cleanly when no live instance answers
APP_BASE/FLAG_BASE (poc_helpers.probe_instance), and the minting tests skip
when the provisioning handoff file is absent. Same TLS policy as
poc_helpers (verify=False against Caddy's internal CA; the assertions are
about service behaviour, not channel TLS).

Run:  cd src && pytest tests/test_smoke.py -v
  (or, inside a running container:  just smoke)
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import subprocess
from pathlib import Path

import pytest

httpx = pytest.importorskip("httpx")
jwt = pytest.importorskip("jwt")
pytest.importorskip("cryptography")

try:  # package import first (pytest rootdir=src), flat fallback second
    from tests import poc_helpers as H
except ImportError:  # pragma: no cover
    import poc_helpers as H

#: provisioning handoff written by quackrates/provision.py:
#: {"key": <private JWK>, "offline_token": <offline refresh JWT>}
MATERIAL_ENV = "POC_KEY_MATERIAL"
DEFAULT_MATERIAL_PATH = "/opt/challenge/state/key_material.json"
SUPERVISORD_CONF = "/opt/challenge/supervisord.conf"


@pytest.fixture()
def client() -> httpx.Client:
    """Module-local HTTP client (shadows the ledger-DB fixture in conftest)."""
    c = H.make_client(timeout=10.0)
    try:
        yield c
    finally:
        c.close()


def _skip_if_down(client: httpx.Client) -> None:
    reason = H.probe_instance(client)
    if reason:
        pytest.skip(reason)


# ---------------------------------------------------------------------------
# provisioning-handoff loading + DPoP token minting (shared by tests 2 & 3)
# ---------------------------------------------------------------------------
def _load_material() -> tuple[dict, str]:
    """(dpop private JWK, offline token) from the provisioning handoff;
    SKIP when the file is absent/unreadable or its shape is unexpected."""
    path = Path(os.environ.get(MATERIAL_ENV) or DEFAULT_MATERIAL_PATH)
    try:
        payload = json.loads(path.read_text())
    except FileNotFoundError:
        pytest.skip(f"provisioning handoff {path} not present (provisioning "
                    "not run yet, or not executing inside the container)")
    except (OSError, ValueError) as exc:
        pytest.skip(f"provisioning handoff {path} unreadable: "
                    f"{exc.__class__.__name__}: {exc}")
    key_jwk = offline_token = None
    if isinstance(payload, dict):
        key_jwk = payload.get("key") or payload.get("private_jwk")
        offline_token = (payload.get("offline_token")
                         or payload.get("refresh_token"))
    if not isinstance(key_jwk, dict) or not isinstance(offline_token, str) \
            or not offline_token:
        pytest.skip(f"provisioning handoff {path} does not hold the expected "
                    "{{'key': <private JWK>, 'offline_token': <jwt>}} shape")
    return key_jwk, offline_token


def _mint_token_response(client: httpx.Client) -> tuple[dict, object, dict]:
    """Refresh the offline token exactly like the desk browser does.
    Returns (token-response-json, private key object, public JWK)."""
    key_jwk, offline_token = _load_material()
    try:
        key = H.private_jwk_to_key(key_jwk)
        public_jwk = H.public_members(key_jwk)  # drops the private member
    except Exception as exc:
        pytest.skip(f"provisioning handoff holds an unusable key: "
                    f"{exc.__class__.__name__}: {exc}")
    token = H.refresh_dpop_token(client, offline_token, key, public_jwk)
    return token, key, public_jwk


def _mint_access_token(client: httpx.Client) -> tuple[str, object, dict]:
    """(access_token, private key object, public JWK) — ready for DPoP calls."""
    token, key, public_jwk = _mint_token_response(client)
    access_token = token.get("access_token")
    assert access_token, f"token endpoint returned no access_token: {token!r}"
    return access_token, key, public_jwk


# ---------------------------------------------------------------------------
# 1. ledger: health, directory, clean all-approved settlement -> record
# ---------------------------------------------------------------------------
def test_ledger_happy_path(client: httpx.Client) -> None:
    _skip_if_down(client)

    resp = client.get(f"{H.APP_BASE}/v1/health")
    assert resp.status_code == 200, f"ledger health: HTTP {resp.status_code}"
    assert resp.json().get("status") == "ok", resp.text[:300]

    resp = client.get(f"{H.APP_BASE}/v1/accounts")
    assert resp.status_code == 200, f"account directory: HTTP {resp.status_code}"
    directory = resp.json()
    assert isinstance(directory, list) and directory, "empty account directory"
    by_id = {a["account_id"]: a["currency"] for a in directory}
    assert H.TEAM_ACCT in by_id, f"{H.TEAM_ACCT} missing from directory {by_id}"
    assert by_id[H.TEAM_ACCT] == "USD"
    assert len(by_id) >= 2, f"expected seeded peer accounts, only got {by_id}"

    # CLEAN file: originator-debited USD lines to a USD-holding peer, benign
    # memos — every phase-1 gate passes and both verdicts must be APPROVED.
    usd_peers = sorted(a for a, ccy in by_id.items()
                       if ccy == "USD" and a != H.TEAM_ACCT)
    assert usd_peers, f"no seeded USD beneficiary besides {H.TEAM_ACCT}: {by_id}"
    beneficiary = usd_peers[0]
    memo_a = "Smoke payment one SMOK-001"
    memo_b = "Smoke payment two SMOK-002"
    payload = H.build_settlement_file(
        originator=H.TEAM_ACCT,
        currency="USD",
        file_date=_dt.date.today().isoformat(),
        lines=[
            (H.TEAM_ACCT, beneficiary, "10.00", "USD", memo_a),
            (H.TEAM_ACCT, beneficiary, "20.50", "USD", memo_b),
        ],
    )
    resp = client.post(f"{H.APP_BASE}/v1/settlements",
                       files={"file": ("smoke-settlement.txt", payload,
                                       "application/octet-stream")})
    assert resp.status_code == 200, f"settlement intake: HTTP {resp.status_code}"
    posted = resp.json()
    assert posted.get("status") == "ACCEPTED", (
        f"clean settlement was not accepted: {posted!r}")
    settlement_id = posted["settlement_id"]

    resp = client.get(f"{H.APP_BASE}/v1/settlements/{settlement_id}")
    assert resp.status_code == 200, (
        f"settlement status: HTTP {resp.status_code}")
    detail = resp.json()
    assert detail.get("status") == "ACCEPTED", detail
    verdicts = [line["verdict"] for line in detail.get("lines", [])]
    assert verdicts, f"no per-line verdicts for settlement {settlement_id}"
    assert all(v == "APPROVED" for v in verdicts), (
        f"a clean line did not come back APPROVED: {detail['lines']!r}")

    # public record (ground truth): both movements posted for this settlement
    resp = client.get(f"{H.APP_BASE}/v1/accounts/{beneficiary}/transactions")
    assert resp.status_code == 200, f"transaction record: HTTP {resp.status_code}"
    mine = [t for t in resp.json() if t.get("settlement_id") == settlement_id]
    assert len(mine) == 2, (
        f"expected 2 posted movements for settlement {settlement_id}, "
        f"got {mine!r}")
    assert all(t["debit_account"] == H.TEAM_ACCT
               and t["credit_account"] == beneficiary for t in mine), mine
    assert {t["memo"] for t in mine} == {memo_a, memo_b}, mine


# ---------------------------------------------------------------------------
# 2. Keycloak: OIDC discovery, JWKS, DPoP-bound refresh from the handoff
# ---------------------------------------------------------------------------
def test_keycloak_token_mint(client: httpx.Client) -> None:
    _skip_if_down(client)

    resp = client.get(f"{H.APP_BASE}/realms/ctf/.well-known/openid-configuration")
    assert resp.status_code == 200, (
        f"openid-configuration: HTTP {resp.status_code}")
    config = resp.json()
    token_endpoint = config.get("token_endpoint")
    jwks_uri = config.get("jwks_uri")
    assert token_endpoint and jwks_uri, (
        f"discovery doc lacks token_endpoint/jwks_uri: {config!r}")

    resp = client.get(jwks_uri)
    assert resp.status_code == 200, f"jwks: HTTP {resp.status_code}"
    assert resp.json().get("keys"), "Keycloak JWKS served an empty key set"

    token, _key, public_jwk = _mint_token_response(client)
    assert token.get("token_type") == "DPoP", (
        f"expected a DPoP token_type, got {token.get('token_type')!r}")
    access_token = token.get("access_token")
    assert access_token, f"no access_token in token response: {token!r}"

    # the access token must be bound to the handoff key (RFC 9449 cnf.jkt)
    claims = jwt.decode(access_token, options={"verify_signature": False})
    assert claims.get("cnf", {}).get("jkt") == H.jwk_thumbprint(public_jwk), (
        "access token cnf.jkt does not match the provisioning DPoP key "
        "thumbprint")


# ---------------------------------------------------------------------------
# 3. resource server: DPoP-authenticated /rates read + flag JPEG delivery
# ---------------------------------------------------------------------------
def test_resource_server_rates_and_flag(client: httpx.Client) -> None:
    _skip_if_down(client)
    access_token, key, public_jwk = _mint_access_token(client)

    resp = H.dpop_get(client, f"{H.APP_BASE}/rates", access_token, key,
                      public_jwk)
    assert resp.status_code == 200, (
        f"/rates with a valid DPoP token: HTTP {resp.status_code} "
        f"{resp.text[:300]}")
    rates = resp.json()  # raises (fails the test) if the body is not JSON
    assert rates, "/rates returned an empty body"

    resp = H.dpop_get(client, f"{H.FLAG_BASE}/flag", access_token, key,
                      public_jwk)
    assert resp.status_code == 200, (
        f"/flag with a valid DPoP token: HTTP {resp.status_code} "
        f"{resp.text[:300]}")
    assert resp.headers.get("content-type", "").startswith("image/jpeg"), (
        f"flag content-type: {resp.headers.get('content-type')!r}")
    assert resp.content.startswith(b"\xff\xd8"), "flag body is not a JPEG"


# ---------------------------------------------------------------------------
# 4. QuackRates desk: page, JS bundle, JSON feed
# ---------------------------------------------------------------------------
def test_quackrates_desk_and_feed(client: httpx.Client) -> None:
    _skip_if_down(client)

    resp = client.get(f"{H.APP_BASE}/")
    assert resp.status_code == 200, f"desk page: HTTP {resp.status_code}"
    assert "text/html" in resp.headers.get("content-type", ""), (
        f"desk content-type: {resp.headers.get('content-type')!r}")
    assert "QuackRates" in resp.text, "desk page body lacks the QuackRates mark"

    resp = client.get(f"{H.APP_BASE}/app.js")
    assert resp.status_code == 200, f"app.js: HTTP {resp.status_code}"

    resp = client.get(f"{H.APP_BASE}/feed")
    assert resp.status_code == 200, f"/feed: HTTP {resp.status_code}"
    assert isinstance(resp.json(), list), "/feed did not return a JSON list"


# ---------------------------------------------------------------------------
# 5. supervisord: every program RUNNING (in-container check)
# ---------------------------------------------------------------------------
def test_all_services_running() -> None:
    try:
        proc = subprocess.run(["supervisorctl", "-c", SUPERVISORD_CONF, "status"],
                              capture_output=True, text=True, timeout=15)
    except FileNotFoundError:
        pytest.skip("supervisorctl binary not available — not running inside "
                    "the container")
    except OSError as exc:
        pytest.skip(f"supervisorctl not runnable: {exc.__class__.__name__}: {exc}")
    if proc.returncode not in (0, 3):
        # 0/3 = status read fine (3 = some program known-but-not-RUNNING, a
        # real failure asserted below); anything else = supervisord not
        # reachable through this config at all.
        pytest.skip(f"supervisord not reachable via {SUPERVISORD_CONF} "
                    f"(exit {proc.returncode}): {proc.stderr.strip()[:300]}")

    programs: dict[str, str] = {}
    for raw in proc.stdout.splitlines():
        parts = raw.split()
        if len(parts) >= 2:
            programs[parts[0]] = parts[1]
    assert programs, (
        f"supervisorctl status reported no programs "
        f"(stdout={proc.stdout!r} stderr={proc.stderr!r})")
    not_running = {n: s for n, s in programs.items() if s != "RUNNING"}
    assert not not_running, f"services not RUNNING: {not_running}"
    assert "quackrates_driver" in programs, (
        f"quackrates_driver missing from supervisor programs {sorted(programs)}")
    assert programs["quackrates_driver"] == "RUNNING", (
        f"quackrates_driver is {programs['quackrates_driver']!r}")
