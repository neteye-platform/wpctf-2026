"""Stateless, server-issued nonce.

    nonce = b64u( jkt || "|" || ts || "|" || HMAC_SHA256(secret, jkt||"|"||ts) )

Bound to a key thumbprint and timestamped, so validation needs no stored
state and the value cannot be forged without the secret. No web-framework
imports (unit-testable standalone).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import time

DEFAULT_MAX_AGE = 300      # a nonce is valid for at most this many seconds
FUTURE_SKEW = 60           # tolerate clock skew this far into the future


def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(value: str) -> bytes:
    pad = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + pad)


class NonceManager:
    """Issue + validate key-bound stateless nonces."""

    def __init__(self, secret: bytes, max_age: int = DEFAULT_MAX_AGE,
                 future_skew: int = FUTURE_SKEW) -> None:
        if not secret:
            raise ValueError("nonce secret must not be empty")
        self._secret = secret
        self.max_age = max_age
        self.future_skew = future_skew

    # -- issuance -------------------------------------------------------------
    def issue(self, jkt: str, now: float | None = None) -> str:
        """Mint a nonce bound to the DPoP key thumbprint `jkt`."""
        ts = str(int(time.time() if now is None else now))
        signed = jkt.encode("ascii") + b"|" + ts.encode("ascii")
        mac = hmac.new(self._secret, signed, hashlib.sha256).digest()
        return _b64u(signed + b"|" + mac)

    # -- validation -----------------------------------------------------------
    def validate(self, nonce: str | None, jkt: str,
                 now: float | None = None) -> tuple[bool, str]:
        """Return (ok, reason). reason in {"", "missing", "malformed",
        "bad_signature", "stale", "too_far_in_future", "key_mismatch"}."""
        if not nonce or not isinstance(nonce, str):
            return False, "missing"
        now = time.time() if now is None else now
        try:
            raw = _b64u_decode(nonce.strip())
            # mac is last => maxsplit keeps any 0x7c byte inside the mac intact
            jkt_b, ts_b, mac = raw.split(b"|", 2)
        except Exception:
            return False, "malformed"

        expected = hmac.new(self._secret, jkt_b + b"|" + ts_b, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, mac):
            return False, "bad_signature"

        try:
            ts = int(ts_b.decode("ascii"))
        except Exception:
            return False, "malformed"

        if ts - now > self.future_skew:
            return False, "too_far_in_future"
        if now - ts > self.max_age:
            return False, "stale"

        if jkt_b != jkt.encode("ascii"):
            return False, "key_mismatch"

        return True, ""
