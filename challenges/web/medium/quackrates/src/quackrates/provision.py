"""One-shot OAuth provisioning for the QuackRates browser client."""
#R# Run by entrypoint.sh as python -m quackrates.provision from /opt/challenge,
#R# after Keycloak AND Caddy are ready (contract C3 — the grant goes through
#R# Caddy at the PUBLIC app origin so the proof's `htu` matches what Keycloak
#R# sees).
#R#
#R# Steps (frozen contract §"QuackRates"):
#R#   1. delete any previous DPoP material/handoff — an old key is NEVER reused;
#R#   2. generate a fresh extractable EC P-256 key pair; the private JWK
#R#      {kty,crv,x,y,d} is WebCrypto-importable for the browser (Phase 4);
#R#   3. read bootstrap credentials from /opt/challenge/secrets/quackrates_bootstrap.json;
#R#   4. DPoP-bound password grant (scope=offline_access) against the PUBLIC
#R#      token endpoint, defensively honoring a use_dpop_nonce retry (Keycloak
#R#      26.8 issues no DPoP nonce, but a compliant client must survive one);
#R#   5. require token_type == DPoP and capture the refresh_token (= offline token);
#R#   6. atomically write the handoff
#R#      /opt/challenge/state/key_material.json = {"key": <private JWK>,
#R#      "offline_token": <str>} for the Playwright driver (localStorage keys
#R#      `key` / `offline_token`).
#R#
#R# The proof helpers below mirror what Phase 4's browser JS does per-request.
from __future__ import annotations

import base64
import json
import os
import sys
import time
import uuid
from pathlib import Path

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec

DEFAULT_TOKEN_ENDPOINT = "https://app.ctf.quack/realms/ctf/protocol/openid-connect/token"
DEFAULT_CLIENT_ID = "quackrates"
DEFAULT_BOOTSTRAP_FILE = "/opt/challenge/secrets/quackrates_bootstrap.json"
DEFAULT_MATERIAL_PATH = "/opt/challenge/state/key_material.json"

# Bounded wait for Caddy/Keycloak warm-up (entrypoint already gates on
# readiness; this absorbs transient 5xx during rollout/restart).
WAIT_SECONDS = int(os.environ.get("PROVISION_WAIT_SECONDS", "90"))
RETRY_DELAY_SECONDS = 2.0


class ProvisionError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# key material — EC P-256, extractable by design (ADR-0003 driver #3)
# ---------------------------------------------------------------------------
def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def generate_dpop_key() -> tuple[ec.EllipticCurvePrivateKey, dict, dict]:
    """(private key object, PUBLIC jwk, PRIVATE jwk) with b64u-unpadded members.

    The private JWK {kty,crv,x,y,d} imports directly into WebCrypto
    (EcKeyImportParams P-256 / ECDSA) — that is the whole point of the design.
    """
    private_key = ec.generate_private_key(ec.SECP256R1())
    numbers = private_key.private_numbers()
    pub = numbers.public_numbers
    public_jwk = {
        "kty": "EC",
        "crv": "P-256",
        "x": _b64u(pub.x.to_bytes(32, "big")),
        "y": _b64u(pub.y.to_bytes(32, "big")),
    }
    private_jwk = dict(public_jwk, d=_b64u(numbers.private_value.to_bytes(32, "big")))
    return private_key, public_jwk, private_jwk


# ---------------------------------------------------------------------------
# DPoP proof construction (reusable; mirrors resource_server/app/auth.py and
# the Phase-4 browser implementation)
# ---------------------------------------------------------------------------
def build_dpop_proof(private_key: ec.EllipticCurvePrivateKey, public_jwk: dict,
                     htm: str, htu: str, nonce: str | None = None,
                     ath: str | None = None) -> str:
    claims: dict = {
        "jti": str(uuid.uuid4()),
        "htm": htm,
        "htu": htu,
        "iat": int(time.time()),
    }
    if nonce:
        claims["nonce"] = nonce
    if ath:
        claims["ath"] = ath
    return jwt.encode(
        claims,
        private_key,
        algorithm="ES256",
        headers={"typ": "dpop+jwt", "alg": "ES256", "jwk": public_jwk},
    )


# ---------------------------------------------------------------------------
# token endpoint interaction
# ---------------------------------------------------------------------------
def _use_dpop_nonce(resp: httpx.Response) -> bool:
    if resp.headers.get("dpop-nonce"):
        return True
    if "use_dpop_nonce" in (resp.headers.get("www-authenticate") or ""):
        return True
    try:
        return "use_dpop_nonce" in str(resp.json().get("error", ""))
    except Exception:
        return False


def _challenge_nonce(resp: httpx.Response) -> str | None:
    nonce = resp.headers.get("dpop-nonce")
    if nonce:
        return nonce.strip()
    www = resp.headers.get("www-authenticate") or ""
    for part in www.split(","):
        key, _, value = part.partition("=")
        if key.strip().lower() == "dpop-nonce":
            return value.strip().strip('"')
    return None


def password_grant(client: httpx.Client, token_endpoint: str, client_id: str,
                   username: str, password: str,
                   private_key: ec.EllipticCurvePrivateKey,
                   public_jwk: dict) -> dict:
    """Password grant with a DPoP proof; bounded retry for a not-yet-ready
    Keycloak/Caddy; one defensive use_dpop_nonce retry per the RFC."""
    deadline = time.monotonic() + WAIT_SECONDS
    nonce: str | None = None
    attempt = 0
    while True:
        attempt += 1
        proof = build_dpop_proof(private_key, public_jwk, "POST", token_endpoint,
                                 nonce=nonce)
        try:
            resp = client.post(
                token_endpoint,
                data={
                    "grant_type": "password",
                    "client_id": client_id,
                    "username": username,
                    "password": password,
                    "scope": "offline_access",
                },
                headers={"DPoP": proof, "Accept": "application/json"},
            )
        except httpx.TransportError as exc:  # Caddy/Keycloak still warming up
            if time.monotonic() >= deadline:
                raise ProvisionError(
                    f"token endpoint unreachable for {WAIT_SECONDS}s: {exc}") from exc
            _log(f"attempt {attempt}: endpoint not reachable ({exc.__class__.__name__}); retrying")
            time.sleep(RETRY_DELAY_SECONDS)
            continue

        if resp.status_code >= 500 or resp.status_code == 429:
            if time.monotonic() >= deadline:
                raise ProvisionError(f"token endpoint unhealthy for {WAIT_SECONDS}s "
                                     f"(last status {resp.status_code})")
            _log(f"attempt {attempt}: HTTP {resp.status_code}; retrying")
            time.sleep(RETRY_DELAY_SECONDS)
            continue

        if resp.status_code in (400, 401) and _use_dpop_nonce(resp) and nonce is None:
            fresh = _challenge_nonce(resp)
            if fresh:
                _log("server demanded a DPoP nonce (unexpected for Keycloak 26.8); retrying with it")
                nonce = fresh
                continue
            raise ProvisionError("server demanded a DPoP nonce but sent no challenge value")

        if resp.status_code == 200:
            try:
                return resp.json()
            except Exception as exc:
                raise ProvisionError(f"token response was not JSON: {resp.text[:300]}") from exc

        body = resp.text[:500].replace("\n", " ")
        raise ProvisionError(f"token endpoint returned HTTP {resp.status_code}: {body}")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def _log(msg: str) -> None:
    print(f"[provision] {msg}", flush=True)


def main() -> int:
    token_endpoint = os.environ.get("TOKEN_ENDPOINT", DEFAULT_TOKEN_ENDPOINT)
    client_id = os.environ.get("QUACKRATES_CLIENT_ID", DEFAULT_CLIENT_ID)
    bootstrap_path = Path(os.environ.get("BOOTSTRAP_FILE", DEFAULT_BOOTSTRAP_FILE))
    material_path = Path(os.environ.get("KEY_MATERIAL_PATH", DEFAULT_MATERIAL_PATH))

    # 1. Always invalidate any previous material first (never reuse an old key).
    if material_path.exists():
        material_path.unlink()

    # 3. bootstrap credentials
    try:
        creds = json.loads(bootstrap_path.read_text())
        username, password = creds["username"], creds["password"]
    except Exception:
        _log("FATAL: provisioning failed: bootstrap credentials unreadable")
        return 1

    # 2. fresh key pair
    private_key, public_jwk, private_jwk = generate_dpop_key()

    # 4./5. DPoP-bound password grant through the PUBLIC origin (Caddy's
    # internal CA; verify=False is accepted for this local-only hop and the
    # credential grant is bound to the DPoP key anyway).
    tls_verify = os.environ.get("PROVISION_TLS_VERIFY", "0").strip().lower() in ("1", "true", "yes")
    try:
        with httpx.Client(verify=tls_verify, timeout=10.0) as client:
            token_json = password_grant(client, token_endpoint, client_id,
                                        username, password, private_key, public_jwk)
    except ProvisionError:
        _log("FATAL: provisioning failed: token exchange failed")
        return 1

    if str(token_json.get("token_type", "")).lower() != "dpop":
        _log("FATAL: provisioning failed: token endpoint returned a non-DPoP token")
        return 1
    offline_token = token_json.get("refresh_token")
    if not offline_token:
        _log("FATAL: provisioning failed: no offline token returned")
        return 1

    # 6. handoff for the Playwright driver (0600, atomic publish; tokens are
    # deliberately never logged)
    material_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"key": private_jwk, "offline_token": offline_token}
    tmp = material_path.with_name(material_path.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    tmp.chmod(0o600)
    tmp.replace(material_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
