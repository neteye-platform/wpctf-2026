"""QuackRates resource server — serves the flag behind request authorization.

Two public origins, one backend; the handler is picked by the forwarded host
(set by Caddy):

  * app.ctf.quack  GET /rates  — reference-rate JSON (static, no user content).
    Full authorization + nonce. CORS allows the app origin and exposes the
    nonce challenge headers so the browser can read 401s.
  * flag.ctf.quack GET /flag   — the protected JPG. Full authorization + nonce,
    plus access-token aud/sub pinning. No CORS grant to the app origin.
  * GET /health on any host — non-mutating liveness, no auth.

Authorization lives in app/auth.py; this module only wires HTTP concerns:
header enforcement, 401 challenge rendering and host routing.
"""
from __future__ import annotations

from pathlib import Path
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from . import config as config_mod
from . import auth as auth_mod
from . import urls as urls_mod
from .nonce import NonceManager
from .token import TokenVerifier, TokenVerificationError

# Innocuous, static reference table — NON-load-bearing (Phase 4 owns the real
# feed). Must never contain user content or the flag.
REFERENCE_RATES = {
    "source": "QuackRates reference desk",
    "base": "USD",
    "updated": "2026-10-12",
    "rates": {
        "EUR": 0.9215,
        "GBP": 0.7845,
        "JPY": 157.10,
        "CHF": 0.8840,
        "CAD": 1.3725,
        "AUD": 1.5240,
        "SEK": 10.6200,
    },
    "note": "Display-only daily reference rates.",
}


class RSState:
    def __init__(self, cfg, tokens: TokenVerifier, nonces: NonceManager,
                 replay: auth_mod.ReplayCache, flag_path: Path) -> None:
        self.cfg = cfg
        self.tokens = tokens
        self.nonces = nonces
        self.replay = replay
        self.flag_path = flag_path


@asynccontextmanager
async def lifespan(app: FastAPI):
    cfg = config_mod.load_config()
    ca: bool | str = cfg.jwks_ca_bundle if cfg.jwks_ca_bundle else cfg.jwks_tls_verify
    tokens = TokenVerifier(cfg.jwks_url, issuer=cfg.issuer, tls_verify=ca)
    nonces = NonceManager(cfg.nonce_secret, max_age=cfg.nonce_max_age)
    replay = auth_mod.ReplayCache()
    flag_path = Path(cfg.flag_image_path)
    assert flag_path.exists() and flag_path.is_file()

    app.state.rs = RSState(cfg, tokens, nonces, replay, flag_path)
    print("resource server running", flush=True)
    yield


app = FastAPI(title="QuackRates Resource Server", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)


# ---------------------------------------------------------------------------
# response helpers
# ---------------------------------------------------------------------------
_DETAIL_SAFE = re.compile(r"[^A-Za-z0-9 ._:\-/=()'\"+]")


def _safe_detail(detail: str) -> str:
    """Keep error_description header-safe (no CR/LF, no quotes games)."""
    return _DETAIL_SAFE.sub("", detail)[:160]


def _auth_challenge(err: auth_mod.AuthError, extra_headers: dict | None = None) -> JSONResponse:
    """401 with `WWW-Authenticate: DPoP error="...", error_description="..."`
    (+ `DPoP-Nonce` for use_dpop_nonce, RFC 9449 §7)."""
    detail = _safe_detail(err.detail)
    parts = [f'DPoP error="{err.error}"']
    if detail:
        parts.append(f'error_description="{detail}"')
    headers = {"WWW-Authenticate": ", ".join(parts)}
    if err.nonce:
        headers["DPoP-Nonce"] = err.nonce
    if extra_headers:
        headers.update(extra_headers)
    return JSONResponse({"error": err.error, "error_description": detail},
                        status_code=401, headers=headers)


def _not_found(extra_headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": "not_found"}, status_code=404,
                        headers=extra_headers or {})


def _rates_cors(cfg) -> dict:
    # Browser is same-origin with the rate API (both app.ctf.quack), but the
    # contract pins these headers anyway; Expose lets the page JS read the
    # nonce challenge on 401s.
    return {
        "Access-Control-Allow-Origin": cfg.app_origin,
        "Vary": "Origin",
        "Access-Control-Allow-Headers": "Content-Type, Authorization, DPoP",
        "Access-Control-Expose-Headers": "DPoP-Nonce, WWW-Authenticate",
    }


# ---------------------------------------------------------------------------
# DPoP authorization pipeline (shared by /rates and /flag)
# ---------------------------------------------------------------------------
def _authorize(request: Request, state: RSState, *, for_flag: bool) -> dict:
    headers = request.headers

    # Single-header enforcement (contract: exactly one DPoP header).
    auth_values = headers.getlist("authorization")
    if len(auth_values) != 1:
        raise auth_mod.AuthError("invalid_request",
                                 "expected exactly one Authorization header")
    dpop_values = headers.getlist("dpop")
    if len(dpop_values) != 1:
        raise auth_mod.AuthError("invalid_request",
                                 "expected exactly one DPoP header")

    # Bearer-rejection (incl. explicit cnf-bound-as-Bearer) + token extraction.
    access_token = auth_mod.extract_access_token(auth_values[0])

    # Access-token authenticity: RS256 sig via JWKS + iss + exp; the flag
    # endpoint additionally pins aud (and sub below). ADR-0003.
    try:
        claims = state.tokens.verify(
            access_token,
            audience=state.cfg.expected_aud if for_flag else None,
        )
    except TokenVerificationError as exc:
        raise auth_mod.AuthError("invalid_token", f"access token rejected: {exc}") from exc

    if for_flag and claims.get("sub") != state.cfg.expected_sub:
        raise auth_mod.AuthError("invalid_token",
                                 "subject not authorized for this resource")

    # htu = PUBLIC url for THIS route's trusted origin (ADR-0005): host pinned
    # to the matched origin so htu never trusts client-influenceable
    # X-Forwarded-Host. query+fragment stripped inside urls.public_url().
    expected_host = state.cfg.flag_host if for_flag else state.cfg.app_host
    public_url = urls_mod.public_url(headers, request.url.path or "/",
                                     host_override=expected_host)

    auth_mod.authorize(
        dpop_values[0],
        access_token=access_token,
        method=request.method,
        public_url=public_url,
        at_claims=claims,
        nonce_mgr=state.nonces,
        replay=state.replay,
    )
    return claims


# ---------------------------------------------------------------------------
# routes
# ---------------------------------------------------------------------------
@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "resource_server"}


@app.api_route("/rates", methods=["GET", "OPTIONS"])
async def rates(request: Request):
    state: RSState = request.app.state.rs
    cors = _rates_cors(state.cfg)

    # C5: the rates handler exists ONLY on the application origin.
    if urls_mod.routing_host(request.headers) != state.cfg.app_host:
        return _not_found()

    if request.method == "OPTIONS":  # CORS preflight
        return Response(status_code=204, headers={
            **cors,
            "Access-Control-Allow-Methods": "GET, OPTIONS",
            "Access-Control-Max-Age": "600",
        })

    try:
        _authorize(request, state, for_flag=False)
    except auth_mod.AuthError as err:
        return _auth_challenge(err, extra_headers=cors)

    return JSONResponse(REFERENCE_RATES, headers=cors)


@app.get("/flag")
async def flag(request: Request):
    state: RSState = request.app.state.rs

    # C5: flag handler ONLY on the flag origin; and NEVER an ACAO granting
    # the app origin — no CORS headers on any flag response (curl solve is
    # explicitly allowed by ADR-0005).
    if urls_mod.routing_host(request.headers) != state.cfg.flag_host:
        return _not_found()

    try:
        _authorize(request, state, for_flag=True)
    except auth_mod.AuthError as err:
        return _auth_challenge(err)

    return FileResponse(state.flag_path, media_type="image/jpeg",
                        headers={"Cache-Control": "no-store"})
