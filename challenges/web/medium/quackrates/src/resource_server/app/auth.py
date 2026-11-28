"""Request authorization for the resource server.

Pure PyJWT + stdlib (no web-framework imports) so this module loads standalone
under unit tests.
"""
# Notes below are `#` comments: tokenize-stripped from the player dist.
# This module is the resource server's last check. It implements every rule
# from the frozen contract (ADR-0003):
#  1. exactly one DPoP header            (enforced by the caller / main.py)
#  2. a cnf-bound token presented as `Bearer` is rejected  (extract_access_token)
#  3. proof header: typ == "dpop+jwt", alg == "ES256", jwk present,
#     NO jku / x5u / x5c header parameters (RFC 9449 §4.2)
#  4. embedded jwk: public-only (no d/p/q/qi/dp/dq/k), kty EC, crv P-256
#  5. proof signature verifies against the embedded jwk (PyJWT, ES256 raw r||s)
#  6. required claims: jti, htm, htu, iat, ath (+ nonce, checked separately so
#     a missing/stale nonce yields use_dpop_nonce + a fresh challenge nonce)
#  7. htm == the HTTP method of the request
#  8. htu == the reconstructed PUBLIC URL (query + fragment stripped)
#  9. iat within window: age <= IAT_MAX_AGE + IAT_SKEW, future skew <= IAT_SKEW
# 10. jti replay cache (sha256(jti), TTL == acceptance window)
# 11. ath == b64u(sha256(ascii(access_token)))            (RFC 9449 §4.3)
# 12. RFC 7638 thumbprint(jwk) == access-token claims["cnf"]["jkt"]
# 13. nonce == an RS-issued, unexpired, key-bound nonce    (app/nonce.py)
# On failure AuthError carries the WWW-Authenticate error code and, for nonce
# problems, a fresh nonce so the caller can emit `DPoP-Nonce` (RFC 9449 §7).
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
import time

import jwt

PROOF_TYP = "dpop+jwt"
PROOF_ALG = "ES256"
PROOF_CURVE = "P-256"
FORBIDDEN_PROOF_HEADERS = ("jku", "x5u", "x5c")
PRIVATE_JWK_MEMBERS = frozenset({"d", "p", "q", "qi", "dp", "dq", "k"})
REQUIRED_PROOF_CLAIMS = ["jti", "htm", "htu", "iat", "ath"]

IAT_MAX_AGE_SECONDS = 10    # proof freshness window   (contract: 10s + 15s skew)
IAT_SKEW_SECONDS = 15       # tolerated clock skew in both directions
REPLAY_TTL_SECONDS = IAT_MAX_AGE_SECONDS + 2 * IAT_SKEW_SECONDS  # >= acceptance window

# RFC 7638 §3.2 required members per key type (canonical-thumbprint inputs).
_THUMBPRINT_MEMBERS = {
    "EC": ("crv", "kty", "x", "y"),
    "RSA": ("e", "kty", "n"),
    "OKP": ("crv", "kty", "x"),
}


# ---------------------------------------------------------------------------
# errors
# ---------------------------------------------------------------------------
class AuthError(Exception):
    """Structured authorization failure; the caller renders it as a 401."""

    def __init__(self, error: str = "invalid_token", detail: str = "",
                 nonce: str | None = None) -> None:
        super().__init__(f"{error}: {detail}" if detail else error)
        self.error = error          # invalid_token | invalid_request | use_dpop_nonce
        self.detail = detail
        self.nonce = nonce          # fresh challenge nonce for use_dpop_nonce


# ---------------------------------------------------------------------------
# base64url helpers (unpadded, RFC 7515 §2)
# ---------------------------------------------------------------------------
def b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64u_decode(value: str) -> bytes:
    pad = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + pad)


# ---------------------------------------------------------------------------
# RFC 7638 JWK thumbprint
# ---------------------------------------------------------------------------
def jwk_thumbprint(jwk: dict) -> str:
    """SHA-256 thumbprint over the canonical JSON of the required members
    (sorted keys, no whitespace): {"crv","kty","x","y"} for EC keys."""
    kty = jwk.get("kty")
    members = _THUMBPRINT_MEMBERS.get(kty)
    if members is None:
        raise AuthError("invalid_token", "unsupported jwk kty for thumbprint")
    canonical = {}
    for member in sorted(members):
        value = jwk.get(member)
        if not isinstance(value, str) or not value:
            raise AuthError("invalid_token", f"jwk missing required member '{member}'")
        canonical[member] = value
    canon = json.dumps(canonical, separators=(",", ":"), sort_keys=True).encode("ascii")
    return b64u_encode(hashlib.sha256(canon).digest())


def access_token_hash_b64u(access_token: str) -> str:
    """Binding hash for the access token (the 'ath' claim)."""
    # ath = b64u(sha256(ascii(access_token))) — RFC 9449 §4.3
    return b64u_encode(hashlib.sha256(access_token.encode("ascii")).digest())


# ---------------------------------------------------------------------------
# unverified payload peek (only used to detect cnf on a Bearer-rejected token)
# ---------------------------------------------------------------------------
def unverified_claims(token: str) -> dict | None:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        claims = json.loads(b64u_decode(parts[1]))
        return claims if isinstance(claims, dict) else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Authorization header parsing (single-header + Bearer-rejection rules)
# ---------------------------------------------------------------------------
def extract_access_token(authorization_header: str) -> str:
    """Return the access token from an `Authorization: DPoP <token>` header.

    Any other scheme is rejected: these endpoints accept only this scheme.
    """
    # A Bearer-presented token that carries a cnf claim (i.e. a key-bound
    # token) is explicitly rejected — it must never be usable without the
    # matching proof.
    value = (authorization_header or "").strip()
    if not value:
        raise AuthError("invalid_request", "missing Authorization header")
    scheme, _, rest = value.partition(" ")
    rest = rest.strip()
    scheme_l = scheme.lower()
    if scheme_l == "dpop":
        if not rest:
            raise AuthError("invalid_request", "empty access token after DPoP scheme")
        return rest
    if scheme_l == "bearer":
        claims = unverified_claims(rest)
        if claims is not None and "cnf" in claims:
            raise AuthError("invalid_token",
                            "DPoP key-bound access token presented as Bearer")
        raise AuthError("invalid_token", "endpoint requires the DPoP token type")
    raise AuthError("invalid_token", f"unsupported authorization scheme '{scheme}'")


# ---------------------------------------------------------------------------
# jti replay cache (in-process; single container => single RS worker)
# ---------------------------------------------------------------------------
class ReplayCache:
    """Stores sha256(jti) with a TTL >= the iat acceptance window."""

    def __init__(self, ttl: float = REPLAY_TTL_SECONDS) -> None:
        self._ttl = ttl
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def seen_before(self, jti: str, now: float | None = None) -> bool:
        """False on first sighting (records it), True on any replay."""
        now = time.time() if now is None else now
        digest = hashlib.sha256(jti.encode("utf-8")).hexdigest()
        with self._lock:
            # Opportunistic prune keeps the map bounded under traffic.
            if len(self._seen) > 4096:
                expired = [k for k, exp in self._seen.items() if exp <= now]
                for k in expired:
                    self._seen.pop(k, None)
            expiry = self._seen.get(digest)
            if expiry is not None and expiry > now:
                return True
            self._seen[digest] = now + self._ttl
            return False


# ---------------------------------------------------------------------------
# the full validation pipeline
# ---------------------------------------------------------------------------
def authorize(
    proof: str,
    *,
    access_token: str,
    method: str,
    public_url: str,
    at_claims: dict,
    nonce_mgr,
    replay: ReplayCache,
    now: float | None = None,
) -> dict:
    """Validate the request credential against the (already signature-verified)
    access-token claims and the request context. Returns the proof claims on
    success; raises AuthError on any failure."""
    # `nonce_mgr` implements issue(jkt) and validate(nonce, jkt) -> (ok, reason).
    now = time.time() if now is None else now

    # --- header checks (RFC 9449 §4.2) ---------------------------------------
    try:
        header = jwt.get_unverified_header(proof)
    except Exception as exc:
        raise AuthError("invalid_token", f"malformed proof: {exc}") from exc

    typ = header.get("typ")
    if not isinstance(typ, str) or typ.lower() != PROOF_TYP:
        raise AuthError("invalid_token", f"proof typ must be '{PROOF_TYP}'")
    if header.get("alg") != PROOF_ALG:
        raise AuthError("invalid_token", f"proof alg must be '{PROOF_ALG}'")
    for forbidden in FORBIDDEN_PROOF_HEADERS:
        if forbidden in header:
            raise AuthError("invalid_token",
                            f"proof header must not contain '{forbidden}'")

    jwk = header.get("jwk")
    if not isinstance(jwk, dict):
        raise AuthError("invalid_token", "proof header must embed the public jwk")
    if jwk.get("kty") != "EC" or jwk.get("crv") != PROOF_CURVE:
        raise AuthError("invalid_token", "proof jwk must be an EC P-256 key")
    for member in jwk:
        if member.lower() in PRIVATE_JWK_MEMBERS:
            raise AuthError("invalid_token",
                            f"proof jwk contains private member '{member}'")

    try:
        proof_key = jwt.PyJWK(jwk).key
    except Exception as exc:
        raise AuthError("invalid_token", f"unusable proof jwk: {exc}") from exc

    # --- signature + required claims ------------------------------------------
    try:
        claims = jwt.decode(
            proof,
            proof_key,
            algorithms=[PROOF_ALG],
            options={
                "verify_aud": False,
                "verify_exp": False,   # proofs carry iat, not exp; freshness below
                "verify_iat": False,   # the window below (10s + 15s skew, both
                                       # directions) is authoritative, not PyJWT's
                "require": REQUIRED_PROOF_CLAIMS,
            },
        )
    except jwt.MissingRequiredClaimError as exc:
        raise AuthError("invalid_token", f"proof missing required claim '{exc.claim}'") from exc
    except Exception as exc:
        raise AuthError("invalid_token", f"proof signature/structure invalid: {exc}") from exc

    # --- claim binding checks (RFC 9449 §4.3) ----------------------------------
    ath = claims.get("ath")
    if not isinstance(ath, str) or not hmac.compare_digest(
            ath, access_token_hash_b64u(access_token)):
        raise AuthError("invalid_token", "ath does not bind the access token")

    if claims.get("htm") != method:
        raise AuthError("invalid_token", "htm does not match the request method")

    if claims.get("htu") != public_url:
        raise AuthError("invalid_token", "htu does not match the public request URL")

    iat = claims.get("iat")
    if not isinstance(iat, int) or isinstance(iat, bool):
        raise AuthError("invalid_token", "iat must be an integer seconds value")
    if iat - now > IAT_SKEW_SECONDS:
        raise AuthError("invalid_token", "iat is too far in the future")
    if now - iat > IAT_MAX_AGE_SECONDS + IAT_SKEW_SECONDS:
        raise AuthError("invalid_token", "iat is stale")

    jti = claims.get("jti")
    if not isinstance(jti, str) or not jti or len(jti) > 255:
        raise AuthError("invalid_token", "jti must be a non-empty short string")
    if replay.seen_before(jti, now=now):
        raise AuthError("invalid_token", "jti replay detected")

    # --- key binding to the access token (cnf.jkt) ------------------------------
    jkt = jwk_thumbprint(jwk)
    cnf = at_claims.get("cnf")
    bound_jkt = cnf.get("jkt") if isinstance(cnf, dict) else None
    if not isinstance(bound_jkt, str) or not bound_jkt:
        raise AuthError("invalid_token", "access token is not DPoP key-bound (no cnf.jkt)")
    if not hmac.compare_digest(jkt, bound_jkt):
        raise AuthError("invalid_token", "proof key thumbprint != access token cnf.jkt")

    # --- RS-issued nonce (always required on protected endpoints) ---------------
    # Missing / stale / invalid nonce => use_dpop_nonce + fresh challenge nonce
    # bound to THIS proof key (RFC 9449 §7 / §5). Enforcing the claim everywhere
    # is the downgrade rule: no key ever gets a nonce-less pass.
    nonce = claims.get("nonce")
    if not isinstance(nonce, str) or not nonce:
        raise AuthError("use_dpop_nonce",
                        "a server nonce is required; retry with the DPoP-Nonce header value",
                        nonce=nonce_mgr.issue(jkt, now=now))
    ok, reason = nonce_mgr.validate(nonce, jkt, now=now)
    if not ok:
        raise AuthError("use_dpop_nonce",
                        f"server nonce invalid ({reason}); retry with the fresh DPoP-Nonce",
                        nonce=nonce_mgr.issue(jkt, now=now))

    return claims
