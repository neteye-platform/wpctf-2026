
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass


def b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def b64u_dec(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


_OID_RSA = bytes.fromhex("06092A864886F70D010101")
_DER_NULL = bytes.fromhex("0500")


def _der_len(length: int) -> bytes:
    if length < 0x80:
        return bytes([length])
    raw = length.to_bytes((length.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(raw)]) + raw


def _der(tag: int, body: bytes) -> bytes:
    return bytes([tag]) + _der_len(len(body)) + body


def _der_int(value: int) -> bytes:
    raw = value.to_bytes((value.bit_length() + 8) // 8, "big")
    return _der(0x02, raw)


def spki_der(n: int, e: int) -> bytes:
    rsa_key = _der(0x30, _der_int(n) + _der_int(e))
    algorithm = _der(0x30, _OID_RSA + _DER_NULL)
    return _der(0x30, algorithm + _der(0x03, b"\x00" + rsa_key))


def spki_pem(n: int, e: int) -> bytes:
    body = base64.b64encode(spki_der(n, e)).decode()
    lines = [body[i : i + 64] for i in range(0, len(body), 64)]
    return (
        "-----BEGIN PUBLIC KEY-----\n"
        + "\n".join(lines)
        + "\n-----END PUBLIC KEY-----\n"
    ).encode()


_SMALL_PRIMES = (
    2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59, 61, 67, 71, 73,
    79, 83, 89, 97, 101, 103, 107, 109, 113, 127, 131, 137, 139, 149, 151, 157, 163,
    167, 173, 179, 181, 191, 193, 197, 199, 211, 223, 227, 229, 233, 239, 241, 251,
)

PUBLIC_EXPONENT = 65537


def _probable_prime(candidate: int, rounds: int = 24) -> bool:
    for small in _SMALL_PRIMES:
        if candidate % small == 0:
            return candidate == small
    d, r = candidate - 1, 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for _ in range(rounds):
        a = secrets.randbelow(candidate - 3) + 2
        x = pow(a, d, candidate)
        if x in (1, candidate - 1):
            continue
        for _ in range(r - 1):
            x = x * x % candidate
            if x == candidate - 1:
                break
        else:
            return False
    return True


def _prime(bits: int) -> int:
    while True:
        candidate = secrets.randbits(bits) | (3 << (bits - 2)) | 1
        if (candidate - 1) % PUBLIC_EXPONENT and _probable_prime(candidate):
            return candidate


@dataclass(frozen=True)
class Key:
    n: int
    e: int
    d: int
    pem: bytes

    @property
    def size(self) -> int:
        return (self.n.bit_length() + 7) // 8

    @property
    def kid(self) -> str:
        canonical = json.dumps(
            {
                "e": b64u(self.e.to_bytes((self.e.bit_length() + 7) // 8, "big")),
                "kty": "RSA",
                "n": b64u(self.n.to_bytes(self.size, "big")),
            },
            separators=(",", ":"),
            sort_keys=True,
        ).encode()
        return b64u(hashlib.sha256(canonical).digest())

    def jwks(self) -> dict:
        return {
            "keys": [
                {
                    "kty": "RSA",
                    "use": "sig",
                    "alg": "RS256",
                    "kid": self.kid,
                    "n": b64u(self.n.to_bytes(self.size, "big")),
                    "e": b64u(self.e.to_bytes((self.e.bit_length() + 7) // 8, "big")),
                }
            ]
        }


def generate_key(bits: int = 2048) -> Key:
    while True:
        p = _prime(bits // 2)
        q = _prime(bits // 2)
        if p == q:
            continue
        n = p * q
        if n.bit_length() != bits:
            continue
        phi = (p - 1) * (q - 1)
        try:
            d = pow(PUBLIC_EXPONENT, -1, phi)
        except ValueError:
            continue
        return Key(n=n, e=PUBLIC_EXPONENT, d=d, pem=spki_pem(n, PUBLIC_EXPONENT))


_SHA256_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")


def _encoded_block(message: bytes, size: int) -> bytes:
    digest_info = _SHA256_DIGEST_INFO + hashlib.sha256(message).digest()
    padding = b"\xff" * (size - len(digest_info) - 3)
    return b"\x00\x01" + padding + b"\x00" + digest_info


def rsa_sign(key: Key, message: bytes) -> bytes:
    block = int.from_bytes(_encoded_block(message, key.size), "big")
    return pow(block, key.d, key.n).to_bytes(key.size, "big")


def rsa_verify(key: Key, message: bytes, signature: bytes) -> bool:
    if len(signature) != key.size:
        return False
    recovered = pow(int.from_bytes(signature, "big"), key.e, key.n)
    return hmac.compare_digest(
        recovered.to_bytes(key.size, "big"), _encoded_block(message, key.size)
    )


MAX_TOKEN_BYTES = 8192


def sign(key: Key, claims: dict) -> str:
    header = b64u(
        json.dumps(
            {"alg": "RS256", "typ": "JWT", "kid": key.kid}, separators=(",", ":")
        ).encode()
    )
    payload = b64u(json.dumps(claims, separators=(",", ":")).encode())
    signature = rsa_sign(key, f"{header}.{payload}".encode())
    return f"{header}.{payload}.{b64u(signature)}"


def verify(key: Key, token: str) -> dict | None:
    if not token or len(token) > MAX_TOKEN_BYTES:
        return None
    try:
        header_b64, payload_b64, signature_b64 = token.split(".")
        header = json.loads(b64u_dec(header_b64))
        signature = b64u_dec(signature_b64)
    except (ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(header, dict) or header.get("alg") != "RS256":
        return None

    signing_input = f"{header_b64}.{payload_b64}".encode()
    if not rsa_verify(key, signing_input, signature):
        return None
    try:
        claims = json.loads(b64u_dec(payload_b64))
    except (ValueError, TypeError, UnicodeDecodeError):
        return None
    return claims if isinstance(claims, dict) else None
