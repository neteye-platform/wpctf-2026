"""Resource-server configuration: env-overridable values with sane defaults."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field

DEFAULT_ISSUER = "https://app.ctf.quack/realms/ctf"
DEFAULT_SUB = "11111111-1111-4111-8111-111111111111"
DEFAULT_AUD = "ctf-api"
DEFAULT_APP_ORIGIN = "app.ctf.quack"
DEFAULT_FLAG_ORIGIN = "flag.ctf.quack"
DEFAULT_FLAG_IMAGE_PATH = "/opt/challenge/state/flag.jpg"

# DPoP proof freshness (frozen contract: "iat window 10s+15s skew"):
# a proof is accepted while its age <= IAT_MAX_AGE + IAT_SKEW and it is not
# dated further in the future than IAT_SKEW.
IAT_MAX_AGE_SECONDS = 10
IAT_SKEW_SECONDS = 15
# Stateless RS-issued nonce validity window (age-bounded per the contract).
NONCE_MAX_AGE_SECONDS = 300


def host_only(origin: str) -> str:
    """`https://app.ctf.quack/x` / `app.ctf.quack` -> `app.ctf.quack` (lowercased)."""
    value = origin.strip()
    if "://" in value:
        value = value.split("://", 1)[1]
    value = value.split("/", 1)[0]
    return value.lower()


@dataclass(frozen=True)
class Config:
    issuer: str
    jwks_url: str
    expected_sub: str
    expected_aud: str
    app_host: str
    flag_host: str
    app_origin: str          # scheme + host, e.g. https://app.ctf.quack (CORS value)
    flag_origin: str
    nonce_secret: bytes = field(repr=False)
    flag_image_path: str
    iat_max_age: int = IAT_MAX_AGE_SECONDS
    iat_skew: int = IAT_SKEW_SECONDS
    nonce_max_age: int = NONCE_MAX_AGE_SECONDS
    jwks_tls_verify: bool = True
    jwks_ca_bundle: str | None = None


def load_config(env: dict | None = None) -> Config:
    env = os.environ if env is None else env

    issuer = env.get("ISSUER", DEFAULT_ISSUER).strip().rstrip("/")
    jwks_url = env.get("JWKS_URL", f"{issuer}/protocol/openid-connect/certs")

    app_origin_host = host_only(env.get("APP_ORIGIN", DEFAULT_APP_ORIGIN))
    flag_origin_host = host_only(env.get("FLAG_ORIGIN", DEFAULT_FLAG_ORIGIN))

    nonce_secret_hex = env.get("RS_NONCE_SECRET", "").strip()
    if nonce_secret_hex:
        nonce_secret = nonce_secret_hex.encode("utf-8")
    else:
        # Not fatal: nonces are stateless and short-lived, so a per-process
        # random secret is safe (clients just re-run the nonce handshake after
        # a restart). The entrypoint normally generates a stable value.
        nonce_secret = secrets.token_bytes(32)

    return Config(
        issuer=issuer,
        jwks_url=jwks_url,
        expected_sub=env.get("EXPECTED_SUB", DEFAULT_SUB),
        expected_aud=env.get("EXPECTED_AUD", DEFAULT_AUD),
        app_host=app_origin_host,
        flag_host=flag_origin_host,
        app_origin=f"https://{app_origin_host}",
        flag_origin=f"https://{flag_origin_host}",
        nonce_secret=nonce_secret,
        flag_image_path=env.get("FLAG_IMAGE_PATH", DEFAULT_FLAG_IMAGE_PATH),
        jwks_tls_verify=env.get("JWKS_TLS_VERIFY", "1").strip().lower() not in ("0", "false", "no"),
        jwks_ca_bundle=env.get("JWKS_CA_BUNDLE") or None,
    )
