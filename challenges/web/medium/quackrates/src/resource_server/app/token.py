"""Keycloak access-token verification: fetch+cache JWKS, verify RS256.

`iss`/`exp` (and `aud` when the caller asks for it) are validated by PyJWT;
`aud`/`sub` pinning per endpoint is the caller's job (main.py). The JWKS
source is injectable (`fetcher`) — tests sign with a local RSA key and inject
its JWKS, so no live Keycloak is needed.
"""
from __future__ import annotations

import threading
import time
from typing import Callable

import httpx
import jwt


class TokenVerificationError(Exception):
    """The access token failed verification (bad signature, iss, exp, aud...)."""


class TokenVerifier:
    """Verifies RS256 access tokens against the issuer's published JWKS.

    kid -> key map is cached; an unknown kid triggers one rate-limited refetch
    (key rotation), so normal traffic never hits the network per request.
    """

    def __init__(self, jwks_url: str, *, issuer: str,
                 fetcher: Callable[[], dict] | None = None,
                 cache_ttl: float = 300.0, min_refetch_interval: float = 30.0,
                 tls_verify: bool | str = True) -> None:
        self.jwks_url = jwks_url
        self.issuer = issuer
        self._fetcher = fetcher                      # test/DI seam -> jwks dict
        self._tls_verify = tls_verify
        self._cache_ttl = cache_ttl
        self._min_refetch = min_refetch_interval
        self._keys: dict[str, object] = {}
        self._fetched_at: float = 0.0
        self._last_attempt: float = 0.0
        self._lock = threading.Lock()

    # -- JWKS management -------------------------------------------------------
    def _fetch_jwks(self) -> dict:
        if self._fetcher is not None:
            return self._fetcher()
        with httpx.Client(verify=self._tls_verify, timeout=5.0) as client:
            resp = client.get(self.jwks_url, headers={"Accept": "application/json"})
            resp.raise_for_status()
            return resp.json()

    def _load_keys(self, force: bool = False) -> None:
        now = time.time()
        with self._lock:
            if self._keys and (now - self._fetched_at) < self._cache_ttl and not force:
                return
            # forced refetch for an unknown kid: at most one every
            # min_refetch — bounds JWKS hammering via forged-kid tokens
            # while letting real key rotation converge
            if force and self._keys and (now - self._last_attempt) < self._min_refetch:
                return
            self._last_attempt = now
            try:
                jwks = self._fetch_jwks()
            except Exception as exc:  # network/parse: keep serving cached keys
                if self._keys:
                    return
                raise TokenVerificationError(f"JWKS unavailable: {exc}") from exc
            keys: dict[str, object] = {}
            for entry in jwks.get("keys", []):
                try:
                    kid = entry.get("kid")
                    if kid:
                        keys[str(kid)] = jwt.PyJWK(entry).key
                except Exception:
                    continue  # skip malformed/unsupported entries defensively
            if not keys:
                if self._keys:
                    return
                raise TokenVerificationError("JWKS contained no usable keys")
            self._keys = keys
            self._fetched_at = now

    # -- verification -------------------------------------------------------------
    def verify(self, token: str, *, audience: str | None = None,
               leeway: float = 0) -> dict:
        """Verify signature (RS256 via JWKS kid), iss, exp; aud only when
        `audience` is given. Returns the claims."""
        if not isinstance(token, str) or not token:
            raise TokenVerificationError("missing access token")
        try:
            kid = jwt.get_unverified_header(token).get("kid")
        except Exception as exc:
            raise TokenVerificationError(f"malformed access token: {exc}") from exc
        if not kid:
            raise TokenVerificationError("access token header has no kid")

        self._load_keys()
        key = self._keys.get(str(kid))
        if key is None:
            self._load_keys(force=True)          # key rotation: one refetch
            key = self._keys.get(str(kid))
        if key is None:
            raise TokenVerificationError(f"unknown signing kid '{kid}'")

        try:
            return jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                issuer=self.issuer,
                audience=audience,
                leeway=leeway,
                options={"verify_aud": audience is not None,
                         "require": ["exp", "iat", "sub", "iss"]},
            )
        except jwt.InvalidTokenError as exc:
            raise TokenVerificationError(str(exc)) from exc
