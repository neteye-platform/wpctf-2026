"""Phase-4 unit tests for the QuackRates browser client (src/quackrates).

Self-contained: no live cluster, no Postgres, no browser.

* The FastAPI backend is exercised with a stubbed feed layer (the real
  fetch_feed_rows is monkeypatched), proving the /feed sink ships
  annotations VERBATIM, the page ships with NO effective CSP, static JS is
  reachable, and no /flag route exists on the app-origin backend (C5).
* The load-bearing browser-side logic (WebCrypto DPoP proofs, unescaped
  feed render, RS-nonce retry, Keycloak nonceless refresh) lives in page
  JS, so its invariants are pinned with structural source checks — enough
  to catch regressions without a headless run (full-chain = P5).
* The Playwright driver's pure helpers (handoff read, init-script build)
  are tested for real; playwright itself is imported lazily inside main(),
  so none of this needs the browser bundle.

Deps missing (fastapi/httpx) -> clean SKIP, never a hard failure.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from unittest.mock import mock_open

import pytest

TESTS_DIR = Path(__file__).resolve().parent
SRC_DIR = TESTS_DIR.parent
QR_DIR = SRC_DIR / "quackrates"
PAGE_DIR = QR_DIR / "page"

# backend.py / driver.py are top-level modules in production (uvicorn
# backend:app, python driver.py from /opt/challenge/quackrates) — mirror it.
if str(QR_DIR) not in sys.path:
    sys.path.insert(0, str(QR_DIR))

BACKEND_SRC = (QR_DIR / "backend.py").read_text()
DRIVER_SRC = (QR_DIR / "driver.py").read_text()
APP_JS_SRC = (PAGE_DIR / "app.js").read_text()
INDEX_HTML_SRC = (PAGE_DIR / "index.html").read_text()

# The ADR-0006 approved payload, exactly as the SQLi plants it.
XSS_ANNOTATION = "<svg onload=alert(1)>"
SAFE_ANNOTATION = "Reserve settlement converted at daily reference rate"
FEED_ROWS = [
    {"movement_id": 1, "annotation": XSS_ANNOTATION},
    {"movement_id": 42, "annotation": SAFE_ANNOTATION},
]

SAMPLE_JWK = {"kty": "EC", "crv": "P-256",
              "x": "Wn87W4TQ7BSJgfbnTZKCE0AhW7q4X9tH2gO4XKmE9TA",
              "y": "v6X2c1TXQDzYrC6XwS2Wo8XbnX9tH2gO4XKmE9TAbcD",
              "d": "6N1xJ4KZ4mYF0m1YU4XKz2cQ0TQ7BSJgfbnTZKCE0AI"}
SAMPLE_TOKEN = "eyJhbGciOiJSUzI1NiJ9.offline-token.payload"


def _squash(text: str) -> str:
    """Whitespace-free view for structural JS/HTML assertions."""
    return re.sub(r"\s+", "", text)


# ---------------------------------------------------------------------------
# backend (FastAPI TestClient, DB stubbed)
# ---------------------------------------------------------------------------
@pytest.fixture()
def backend():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    return pytest.importorskip("backend")


@pytest.fixture()
def qr_client(backend, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(backend, "fetch_feed_rows", lambda: list(FEED_ROWS))
    return TestClient(backend.app)


def test_feed_returns_annotations_verbatim(qr_client):
    """The XSS sink source: rows come back raw, never HTML-escaped."""
    resp = qr_client.get("/feed")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    body = resp.json()
    assert body == FEED_ROWS
    assert body[0]["annotation"] == XSS_ANNOTATION
    assert isinstance(body[0]["movement_id"], int)
    # verbatim in the wire bytes too: no entity encoding anywhere
    assert XSS_ANNOTATION in resp.text
    assert "&lt;" not in resp.text
    assert "&#34;" not in resp.text and "&amp;" not in resp.text


def test_feed_degrades_without_database(qr_client, backend, monkeypatch):
    def boom() -> list[dict]:
        raise RuntimeError("database is down")

    monkeypatch.setattr(backend, "fetch_feed_rows", boom)
    resp = qr_client.get("/feed")
    assert resp.status_code == 503
    assert resp.json() == []


def test_feed_query_is_the_frozen_read_only_select():
    normalized = re.sub(r'[\s"]+', "", BACKEND_SRC)
    expected = re.sub(r"\s+", "",
                      "SELECT movement_id, annotation FROM shared.rate_annotations "
                      "ORDER BY created_at DESC LIMIT 20")
    assert expected in normalized
    for verb in ("INSERT", "UPDATE", "DELETE", "DROP", "TRUNCATE"):
        assert not re.search(rf'"\s*{verb}\b', BACKEND_SRC, re.IGNORECASE), (
            f"quackrates backend must stay read-only, found {verb}")


def test_page_and_assets_ship_no_csp(qr_client):
    for path in ("/", "/feed", "/app.js"):
        resp = qr_client.get(path)
        assert resp.status_code == 200, path
        assert "content-security-policy" not in resp.headers, path
    # and no CSP baked into the document itself (meta http-equiv)
    assert "Content-Security-Policy" not in INDEX_HTML_SRC


def test_index_page_served_and_loads_app_js(qr_client):
    resp = qr_client.get("/")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert 'src="/app.js"' in resp.text
    assert 'id="feed"' in resp.text  # the unescaped render target exists


def test_app_js_is_reachable_as_static(qr_client):
    resp = qr_client.get("/app.js")
    assert resp.status_code == 200
    assert "javascript" in resp.headers["content-type"]
    assert "crypto.subtle.importKey" in resp.text


def test_no_flag_route_on_quackrates_backend(qr_client, backend):
    """C5: app origin has no route to the flag handler; /flag lands here and
    MUST 404 (Caddy catch-all)."""
    resp = qr_client.get("/flag")
    assert resp.status_code == 404
    paths = {getattr(route, "path", "") for route in backend.app.routes}
    assert "/flag" not in paths


def test_feed_and_page_need_no_auth(qr_client):
    assert qr_client.get("/feed").status_code == 200
    assert qr_client.get("/").status_code == 200


# ---------------------------------------------------------------------------
# app.js — load-bearing browser workload invariants (source-structure checks)
# ---------------------------------------------------------------------------
def test_app_js_imports_extractable_private_jwk():
    assert re.search(
        r'crypto\.subtle\.importKey\(\s*"jwk",\s*\w+\.privateJwk,\s*'
        r'\{\s*name:\s*"ECDSA",\s*namedCurve:\s*"P-256"\s*\},\s*true,\s*\["sign"\]\s*\)',
        APP_JS_SRC, re.DOTALL), "private JWK must import extractable for ECDSA/P-256"
    assert 'localStorage.getItem("key")' in APP_JS_SRC
    assert 'localStorage.getItem("offline_token")' in APP_JS_SRC
    # proof headers must carry the PUBLIC key only (no d)
    assert re.search(r'const publicJwk = \{ kty:.*x: stored\.x, y: stored\.y \}',
                     APP_JS_SRC, re.DOTALL)
    assert "d: publicJwk" not in APP_JS_SRC


def test_app_js_proof_shape_rfc9449():
    assert 'typ: "dpop+jwt"' in APP_JS_SRC
    assert 'alg: "ES256"' in APP_JS_SRC
    for claim in ("jti:", "htm:", "htu:", "iat:"):
        assert claim in APP_JS_SRC
    assert "crypto.randomUUID()" in APP_JS_SRC
    assert re.search(r"claims\.ath = await sha256b64u\(accessToken\)", APP_JS_SRC)
    assert re.search(r"claims\.nonce = nonce", APP_JS_SRC)
    # ECDSA/SHA-256 via WebCrypto -> raw r||s used directly as the JWS sig
    assert re.search(r'crypto\.subtle\.sign\(\s*\{\s*name:\s*"ECDSA",\s*hash:\s*"SHA-256"\s*\}',
                     APP_JS_SRC, re.DOTALL)
    # base64url must be unpadded
    assert "replace(/=+$/" in APP_JS_SRC


def test_app_js_rate_call_uses_dpop_auth_with_ath_and_nonce_retry():
    flat = _squash(APP_JS_SRC)
    # Authorization: DPoP <at> header
    assert '"Authorization":"DPoP"+at' in flat
    # fresh proof WITH ath for the resource call
    assert 'signProof("GET",RATES_URL,{accessToken:at})' in flat
    # one-shot retry on 401 reading the CORS-exposed DPoP-Nonce header,
    # with a brand-new proof (nonce + ath) — RS nonce, not Keycloak's
    assert "resp.status===401" in flat
    assert 'headers.get("DPoP-Nonce")' in flat
    assert 'signProof("GET",RATES_URL,{accessToken:at,nonce:challenge})' in flat
    assert flat.count('signProof("GET",RATES_URL') == 2  # exactly initial + one retry


def test_app_js_refresh_is_offline_grant_without_keycloak_nonce():
    flat = _squash(APP_JS_SRC)
    assert 'grant_type:"refresh_token"' in flat
    assert 'client_id:CLIENT_ID' in flat
    assert 'refresh_token:desk.offlineToken' in flat
    # FIRST token-endpoint proof carries NO nonce/ath options at all
    assert re.search(r'signProof\(\s*"POST",\s*TOKEN_ENDPOINT\s*\)', APP_JS_SRC), (
        "Keycloak issues no DPoP nonce: the primary refresh proof must be nonceless")
    # a nonce-carrying POST proof exists at most as the defensive retry
    retries = re.findall(
        r'signProof\(\s*"POST",\s*TOKEN_ENDPOINT,\s*\{\s*nonce:', APP_JS_SRC)
    assert len(retries) == 1
    # ...and that retry fires ONLY when the response actually challenged
    assert "if ((resp.status === 400 || resp.status === 401) && challenge)" in APP_JS_SRC
    # token endpoint + client follow the frozen contract
    assert '"/realms/ctf/protocol/openid-connect/token"' in APP_JS_SRC
    assert 'CLIENT_ID = "quackrates"' in APP_JS_SRC


def test_app_js_refresh_schedule_is_third_interval():
    # N = 30s ticks, AT lifetime 70s, small skew => ~3rd tick refreshes
    assert re.search(r"RATE_INTERVAL_MS\s*=\s*30000", APP_JS_SRC)
    assert re.search(r"FALLBACK_AT_LIFETIME_S\s*=\s*70", APP_JS_SRC)
    skew = re.search(r"REFRESH_SKEW_S\s*=\s*(\d+)", APP_JS_SRC)
    assert skew and int(skew.group(1)) <= 70 - 2 * 30, (
        "skew must keep the refresh at the 3rd N-interval (2N < lifetime < 3N)")
    assert re.search(r"now >= desk\.tokenExpiresAt - REFRESH_SKEW_S", APP_JS_SRC)


def test_app_js_feed_render_is_unescaped_innerhtml():
    """ADR-0006 sink: innerHTML = annotations joined, zero escaping."""
    flat = _squash(APP_JS_SRC)
    assert 'feedEl.innerHTML=items.map((item)=>item.annotation).join("");' in flat
    assert "escapeHtml" not in APP_JS_SRC
    assert "createTextNode" not in APP_JS_SRC
    assert "textContent=item.annotation" not in flat


def test_app_js_never_touches_the_flag_endpoint():
    """ADR-0003/C5: the flag is not part of QuackRates' workload; the page
    must not even name it."""
    combined = APP_JS_SRC + INDEX_HTML_SRC
    assert not re.search(r"/flag|flag\.ctf|FLAG", combined), (
        "page workload must never reference the flag endpoint/origin")


# ---------------------------------------------------------------------------
# driver.py — handoff -> localStorage injection (pure parts, for real)
# ---------------------------------------------------------------------------
def test_driver_launch_and_injection_contract_in_source():
    assert '"--no-sandbox"' in DRIVER_SRC
    assert '"--disable-dev-shm-usage"' in DRIVER_SRC
    assert '"--ignore-certificate-errors"' in DRIVER_SRC
    assert "ignore_https_errors=True" in DRIVER_SRC
    assert "add_init_script" in DRIVER_SRC
    assert '"/opt/challenge/state/key_material.json"' in DRIVER_SRC
    assert '"https://app.ctf.quack/"' in DRIVER_SRC
    assert "while True:" in DRIVER_SRC  # page kept alive for its timers


def test_driver_load_material_reads_handoff(monkeypatch):
    driver = pytest.importorskip("driver")
    handoff = json.dumps({"key": SAMPLE_JWK, "offline_token": SAMPLE_TOKEN})
    monkeypatch.setattr(driver, "open", mock_open(read_data=handoff), raising=False)
    jwk, token = driver.load_material(wait_seconds=5)
    assert jwk == SAMPLE_JWK
    assert token == SAMPLE_TOKEN


def test_driver_load_material_waits_bounded(monkeypatch):
    driver = pytest.importorskip("driver")
    def _absent(*_a, **_k):
        raise FileNotFoundError("handoff not provisioned yet")
    monkeypatch.setattr(driver, "open", _absent, raising=False)
    # provisioning may lag: absent file must raise only after the (zero)
    # budget, never hang and never raise a bare FileNotFoundError
    with pytest.raises(RuntimeError):
        driver.load_material(wait_seconds=0)


def test_driver_load_material_rejects_public_only_key(monkeypatch):
    driver = pytest.importorskip("driver")
    public_only = {k: v for k, v in SAMPLE_JWK.items() if k != "d"}
    handoff = json.dumps({"key": public_only, "offline_token": SAMPLE_TOKEN})
    monkeypatch.setattr(driver, "open", mock_open(read_data=handoff), raising=False)
    with pytest.raises(RuntimeError):
        driver.load_material(wait_seconds=0)


def test_driver_init_script_seeds_both_localstorage_keys():
    driver = pytest.importorskip("driver")
    script = driver.build_init_script(SAMPLE_JWK, SAMPLE_TOKEN)
    assert 'localStorage.setItem("key"' in script
    assert 'localStorage.setItem("offline_token"' in script
    # values survive JS-string round-trip: the embedded literal parses back
    m = re.search(r'localStorage\.setItem\("key", ("(?:[^"\\]|\\.)*")\);', script)
    assert m and json.loads(json.loads(m.group(1))) == SAMPLE_JWK
    m = re.search(r'localStorage\.setItem\("offline_token", ("(?:[^"\\]|\\.)*")\);', script)
    assert m and json.loads(m.group(1)) == SAMPLE_TOKEN
