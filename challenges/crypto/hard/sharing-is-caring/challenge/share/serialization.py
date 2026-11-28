"""Versioned, deterministic wire formats for the challenge protocol.

The protocol never hashes a JSON representation.  Blocks, signatures, and
challenge inputs use the binary formats below.  JSON is provided only as a
canonical transport representation for API request and response bodies.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from .secp256k1 import (
    GENERATOR_ORDER,
    Point,
    encode_point,
    encode_scalar,
)

SERIALIZATION_VERSION: Final[int] = 1
DOMAIN_BLOCK: Final[bytes] = b"SIC/BLOCK\x00\x01"
DOMAIN_SIGNATURE: Final[bytes] = b"SIC/SIGNATURE\x00\x01"
DOMAIN_CHALLENGE: Final[bytes] = b"SIC/CHALLENGE\x00\x01"
DOMAIN_API: Final[bytes] = b"SIC/API\x00\x01"
HASH_SIZE: Final[int] = 32
LENGTH_SIZE: Final[int] = 4


def _length_prefixed(value: bytes) -> bytes:
    if len(value) >= 1 << (8 * LENGTH_SIZE):
        raise ValueError("field is too long")
    return len(value).to_bytes(LENGTH_SIZE, "big") + value


def _require_hash(value: bytes, field_name: str) -> bytes:
    if not isinstance(value, bytes) or len(value) != HASH_SIZE:
        raise ValueError(f"{field_name} must be exactly 32 bytes")
    return value


@dataclass(frozen=True, slots=True)
class Block:
    """A blockchain link.

    ``previous_hash`` is always a 32-byte value.  For the trusted genesis
    block it is the random 32-byte Würth IT root value; for every ordinary
    block it is the SHA-256 hash of the preceding block.
    """

    previous_hash: bytes
    payload: str

    def __post_init__(self) -> None:
        _require_hash(self.previous_hash, "previous_hash")
        if not isinstance(self.payload, str):
            raise TypeError("payload must be a string")
        try:
            self.payload.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("payload must be valid UTF-8") from exc


@dataclass(frozen=True, slots=True)
class Signature:
    """A distributed signature represented by canonical scalars ``(c, z)``."""

    c: int
    z: int

    def __post_init__(self) -> None:
        encode_scalar(self.c)
        encode_scalar(self.z)


def serialize_block(block: Block) -> bytes:
    """Serialize a block with explicit domains and length-prefixed fields."""

    payload = block.payload.encode("utf-8")
    return (
        DOMAIN_BLOCK + _length_prefixed(block.previous_hash) + _length_prefixed(payload)
    )


def block_hash(block: Block) -> bytes:
    return hashlib.sha256(serialize_block(block)).digest()


def serialize_signature(signature: Signature) -> bytes:
    return DOMAIN_SIGNATURE + encode_scalar(signature.c) + encode_scalar(signature.z)


def parse_signature(data: bytes) -> Signature:
    """Parse the canonical 65-byte signature representation."""

    expected_size = len(DOMAIN_SIGNATURE) + 64
    if not isinstance(data, bytes) or len(data) != expected_size:
        raise ValueError("signature has an invalid length")
    if data[: len(DOMAIN_SIGNATURE)] != DOMAIN_SIGNATURE:
        raise ValueError("signature has an invalid domain or version")
    offset = len(DOMAIN_SIGNATURE)
    from .secp256k1 import parse_scalar

    return Signature(
        parse_scalar(data[offset : offset + 32]), parse_scalar(data[offset + 32 :])
    )


def serialize_challenge_input(
    verification_key: Point, nonce: Point, block: Block
) -> bytes:
    """Serialize ``X | R | Block`` for the protocol challenge hash."""

    return (
        DOMAIN_CHALLENGE
        + encode_point(verification_key)
        + encode_point(nonce)
        + serialize_block(block)
    )


def challenge_hash(verification_key: Point, nonce: Point, block: Block) -> int:
    """Calculate ``H(X | R | Block)`` as a scalar in ``Z_p``."""

    digest = hashlib.sha256(
        serialize_challenge_input(verification_key, nonce, block)
    ).digest()
    return int.from_bytes(digest, "big") % GENERATOR_ORDER


def _json_value(value: Any) -> Any:
    """Validate the deliberately small, deterministic API JSON data model."""

    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, (float, bytes)):
        raise TypeError("API values may not contain floats or bytes")
    if isinstance(value, Mapping):
        if any(not isinstance(key, str) for key in value):
            raise TypeError("API object keys must be strings")
        return {key: _json_value(value[key]) for key in sorted(value)}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    raise TypeError(f"unsupported API value: {type(value).__name__}")


def serialize_api_object(value: Mapping[str, Any]) -> bytes:
    """Serialize an API request/response object deterministically as UTF-8.

    This is a transport format only.  Cryptographic hashes use the binary
    block and challenge formats above.
    """

    normalized = _json_value(value)
    encoded = json.dumps(
        normalized,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return DOMAIN_API + _length_prefixed(encoded)
