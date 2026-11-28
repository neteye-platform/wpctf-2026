"""Live-instance integration tests — the negative controls the G2 oracle gate
asked P5 to add (implement-challenge.md § "G2 risks to honor in P4/P5"),
plus ADR-0004 §Validation's "each link is load-bearing" controls:

  1. test_rogue_token_rejected_by_real_rs_wiring
       An access token signed by a LOCAL RSA key with a self-chosen cnf.jkt
       (perfectly well-formed claims, correct sub/aud/iss, EXPERT proof built
       with the matching ES256 key) is rejected by BOTH the real /flag and
       /rates endpoints -> the resource server genuinely verifies the AT
       signature against the live Keycloak JWKS; no self-mint shortcut.
       (Would have caught G2 defect CRITICAL#1 class: wrong principal wiring.)

  2. test_token_without_key_insufficient
       A (simulated) token presented WITHOUT a DPoP proof, presented as
       Bearer, or proven with a DIFFERENT key than its cnf.jkt -> 401 at
       /flag every time. A stolen token alone never suffices (ADR-0003/0004
       credential boundary). poc_full_chain L6b repeats this matrix with a
       REAL Keycloak-signed token obtained through the live XSS theft.

  3. test_page_cannot_read_flag_cross_origin
       The flag origin emits NO Access-Control-Allow-Origin for the app
       origin on preflight or on the (401) GET, and app.ctf.quack has no
       /flag route -> the in-page fetch is dead code (contract C5).

All three SKIP cleanly when no live instance answers APP_BASE/FLAG_BASE
(defaults https://app.ctf.quack / https://flag.ctf.quack — add /etc/hosts
entries pointing them at the container). TLS against Caddy's internal CA is
verify=False by default; see poc_helpers for why that is assertion-safe.

Run:  cd src && pytest tests/test_integration.py -v
"""
from __future__ import annotations

import pytest

httpx = pytest.importorskip("httpx")
jwt = pytest.importorskip("jwt")
pytest.importorskip("cryptography")

try:  # package import first (pytest rootdir=src), flat fallback second
    from tests import poc_helpers as H
except ImportError:  # pragma: no cover
    import poc_helpers as H

FLAG_URL = f"{H.FLAG_BASE}/flag"
RATES_URL = f"{H.APP_BASE}/rates"
APP_ORIGIN = H.APP_BASE


@pytest.fixture(scope="module")
def live() -> httpx.Client:
    """httpx client against the live deployment; SKIP when it is not up."""
    client = H.make_client(timeout=10.0)
    problem = H.probe_instance(client)
    if problem:
        client.close()
        pytest.skip(problem)
    yield client
    client.close()


def _dpop_error(resp: httpx.Response) -> str:
    try:
        return str(resp.json().get("error", ""))
    except Exception:
        return ""


def _dpop_desc(resp: httpx.Response) -> str:
    try:
        return str(resp.json().get("error_description", ""))
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# 1. rogue-token rejection through the REAL resource-server wiring
# ---------------------------------------------------------------------------
def test_rogue_token_rejected_by_real_rs_wiring(live: httpx.Client) -> None:
    """G2-requested control (i): a locally-forged RS256 token whose claims are
    perfect (iss = live issuer, aud = ctf-api, sub = the pinned principal) and
    whose DPoP proof is fully RFC-9449-correct must be rejected because the
    SIGNATURE key is not in Keycloak's JWKS. If this ever returns 200, the RS
    is trusting self-minted tokens — the entire chain's last boundary is gone."""
    proof_priv, proof_pub, _ = H.generate_dpop_key()
    rogue_at, _ = H.forge_rogue_rsa_token(H.jwk_thumbprint(proof_pub))

    for url, where in ((FLAG_URL, "flag origin /flag"),
                       (f"{H.APP_BASE}/rates", "app origin /rates")):
        resp = live.get(url, headers=H.dpop_headers(proof_priv, proof_pub,
                                                    "GET", url, rogue_at))
        assert resp.status_code == 401, (
            f"rogue-signed token ACCEPTED by {where} — RS is not verifying AT "
            f"signatures against the Keycloak JWKS")
        # Rejection must be a token-authenticity failure, NOT the (earlier,
        # orthogonal) nonce handshake challenge: proves the sig check fired.
        assert _dpop_error(resp) == "invalid_token", (
            f"{where}: expected invalid_token for a rogue signature, got "
            f"{_dpop_error(resp)!r} ({_dpop_desc(resp)!r})")
        assert "use_dpop_nonce" not in resp.headers.get("www-authenticate", "")
        # a fresh, equally valid proof must not help either
        retry = live.get(url, headers=H.dpop_headers(proof_priv, proof_pub,
                                                     "GET", url, rogue_at))
        assert retry.status_code == 401 and _dpop_error(retry) == "invalid_token"

    # sanity: the forged token really does carry the pinned principal and a
    # jkt matching OUR proof key — the ONLY deviation is its signing key
    claims = jwt.decode(rogue_at, options={"verify_signature": False})
    assert claims["sub"] == H.EXPECTED_SUB
    assert claims["aud"] == H.EXPECTED_AUD
    assert claims["iss"] == H.ISSUER
    assert claims["cnf"]["jkt"] == H.jwk_thumbprint(proof_pub)


# ---------------------------------------------------------------------------
# 2. a token without its bound key is worthless
# ---------------------------------------------------------------------------
def test_token_without_key_insufficient(live: httpx.Client) -> None:
    """Stolen-token-alone controls at /flag. The token here is signature-
    forged (no live path exists to mint a valid one without the XSS), but the
    rejection layers exercised are the token-independent gates the RS runs
    BEFORE or BESIDES signature verification: single-DPoP-header enforcement,
    Bearer-presentation rejection of cnf-bound tokens, and key-binding.
    poc_full_chain L6b runs the identical matrix with a REAL token."""
    bound_priv, bound_pub, _ = H.generate_dpop_key()
    rogue_at, _ = H.forge_rogue_rsa_token(H.jwk_thumbprint(bound_pub))

    # (a) valid-looking DPoP token, NO proof header at all
    resp = live.get(FLAG_URL, headers={"Authorization": f"DPoP {rogue_at}"})
    assert resp.status_code == 401, "token without any DPoP proof was accepted"
    assert _dpop_error(resp) in ("invalid_request", "invalid_token")

    # (b) cnf-bound token presented under the Bearer scheme (classic theft
    # replay): rejected by scheme policy BEFORE signature checks, so this
    # control is equally true for a real stolen token.
    headers = H.dpop_headers(bound_priv, bound_pub, "GET", FLAG_URL, rogue_at)
    headers["Authorization"] = f"Bearer {rogue_at}"
    resp = live.get(FLAG_URL, headers=headers)
    assert resp.status_code == 401, "cnf-bound token accepted as Bearer"
    assert _dpop_error(resp) == "invalid_token"
    assert "bearer" in _dpop_desc(resp).lower(), (
        f"expected the cnf-as-Bearer rejection, got {_dpop_desc(resp)!r}")

    # (c) structurally valid proof signed by a DIFFERENT key than cnf.jkt
    other_priv, other_pub, _ = H.generate_dpop_key()
    resp = live.get(FLAG_URL, headers=H.dpop_headers(other_priv, other_pub,
                                                     "GET", FLAG_URL, rogue_at))
    assert resp.status_code == 401, "mismatched-proof key accepted"
    assert _dpop_error(resp) == "invalid_token"

    # (d) no Authorization header at all
    resp = live.get(FLAG_URL, headers=H.dpop_headers(bound_priv, bound_pub,
                                                     "GET", FLAG_URL))
    assert resp.status_code == 401, "proof without a token was accepted"


# ---------------------------------------------------------------------------
# 3. the page origin cannot read the flag endpoint cross-origin
# ---------------------------------------------------------------------------
def test_page_cannot_read_flag_cross_origin(live: httpx.Client) -> None:
    """Contract C5 / ADR-0004: the QuackRates page (origin app.ctf.quack) must
    have no CORS path to the flag. Assert NO Access-Control-Allow-Origin
    anywhere on the flag origin, and no /flag route on the app origin."""
    origin_headers = {"Origin": APP_ORIGIN}

    # CORS preflight from the page origin
    resp = live.options(FLAG_URL, headers={
        **origin_headers,
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization,dpop",
    })
    acao = resp.headers.get("access-control-allow-origin")
    assert acao is None or APP_ORIGIN not in acao, (
        f"flag origin granted CORS to the page origin on preflight: {acao!r}")
    # strongest form per implementation note: flag responses carry NO CORS
    # headers at all (curl solve is allowed; browsers are simply not granted)
    assert "access-control-allow-origin" not in resp.headers, (
        f"unexpected ACAO on preflight: {dict(resp.headers)}")

    # actual (unauthenticated -> 401) GET with the page Origin
    resp = live.get(FLAG_URL, headers=origin_headers)
    assert resp.status_code in (401, 404), (
        f"unexpected status for anonymous /flag GET: {resp.status_code}")
    acao = resp.headers.get("access-control-allow-origin")
    assert acao is None or APP_ORIGIN not in acao, (
        f"flag origin echoes ACAO for {APP_ORIGIN} on GET: {acao!r} — the "
        "in-page fetch could read the flag JPG")
    assert "access-control-allow-origin" not in resp.headers

    # and the app origin must not route /flag at all (P4 pin: quackrates
    # backend has no /flag; Caddy catch-all -> 404)
    resp = live.get(f"{H.APP_BASE}/flag", headers=origin_headers)
    assert resp.status_code == 404, (
        f"{H.APP_BASE}/flag returned {resp.status_code}, expected 404 — "
        "the app origin must have no route to the flag handler")
