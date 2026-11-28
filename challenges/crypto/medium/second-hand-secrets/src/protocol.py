"""Wire-format and cryptographic helpers for telemetryd protocol version 1."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Final

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

HELLO: Final = 0x01
WELCOME: Final = 0x02
DATA: Final = 0x03
ACK: Final = 0x04

PUBLIC_KEY_SIZE: Final = 32
SESSION_ID_SIZE: Final = 16
NONCE_SIZE: Final = 12
TAG_SIZE: Final = 16
MAX_FRAME_LENGTH: Final = 1 << 20
HKDF_INFO: Final = b"telemetryd/v1/metrics"


class ProtocolError(ValueError):
    """Raised when an incoming telemetry frame is malformed."""


@dataclass(frozen=True)
class DataRecord:
    """The encrypted components carried by a DATA frame."""

    sequence: int
    nonce: bytes
    ciphertext: bytes
    tag: bytes


def _require_length(value: bytes, expected: int, label: str) -> None:
    if len(value) != expected:
        raise ProtocolError(f"{label} must be {expected} bytes, got {len(value)}")


def _require_uint32(value: int, label: str) -> None:
    if not 0 <= value <= 0xFFFF_FFFF:
        raise ProtocolError(f"{label} must fit in uint32")


def encode_frame(frame_type: int, payload: bytes) -> bytes:
    """Return one length-prefixed telemetry frame."""
    if not 0 <= frame_type <= 0xFF:
        raise ProtocolError("frame type must fit in uint8")
    frame_length = 1 + len(payload)
    if frame_length > MAX_FRAME_LENGTH:
        raise ProtocolError("frame is too large")
    return struct.pack("!IB", frame_length, frame_type) + payload


def decode_frame(frame: bytes) -> tuple[int, bytes]:
    """Decode one complete length-prefixed frame; useful for tests."""
    if len(frame) < 5:
        raise ProtocolError("frame is shorter than its header")
    frame_length, frame_type = struct.unpack("!IB", frame[:5])
    if not 1 <= frame_length <= MAX_FRAME_LENGTH:
        raise ProtocolError("invalid frame length")
    if len(frame) != 4 + frame_length:
        raise ProtocolError("frame length does not match payload")
    return frame_type, frame[5:]


def read_frame(stream) -> tuple[int, bytes]:
    """Read a complete frame from an asyncio StreamReader-like object."""
    # Kept synchronous for sockets; asyncio users should use read_frame_async.
    header = recv_exact(stream, 4)
    frame_length = struct.unpack("!I", header)[0]
    if not 1 <= frame_length <= MAX_FRAME_LENGTH:
        raise ProtocolError("invalid frame length")
    body = recv_exact(stream, frame_length)
    return body[0], body[1:]


def recv_exact(sock, length: int) -> bytes:
    """Read exactly *length* bytes from a blocking socket."""
    chunks: list[bytes] = []
    remaining = length
    while remaining:
        chunk = sock.recv(remaining)
        if not chunk:
            raise EOFError("peer closed the stream before a complete frame arrived")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def hello_payload(client_public: bytes) -> bytes:
    _require_length(client_public, PUBLIC_KEY_SIZE, "client public key")
    return client_public


def parse_hello(payload: bytes) -> bytes:
    _require_length(payload, PUBLIC_KEY_SIZE, "HELLO payload")
    return payload


def welcome_payload(session_id: bytes, server_public: bytes) -> bytes:
    _require_length(session_id, SESSION_ID_SIZE, "session ID")
    _require_length(server_public, PUBLIC_KEY_SIZE, "server public key")
    return session_id + server_public


def parse_welcome(payload: bytes) -> tuple[bytes, bytes]:
    _require_length(payload, SESSION_ID_SIZE + PUBLIC_KEY_SIZE, "WELCOME payload")
    return payload[:SESSION_ID_SIZE], payload[SESSION_ID_SIZE:]


def ack_payload(sequence: int) -> bytes:
    _require_uint32(sequence, "sequence")
    return struct.pack("!I", sequence)


def parse_ack(payload: bytes) -> int:
    _require_length(payload, 4, "ACK payload")
    return struct.unpack("!I", payload)[0]


def data_payload(record: DataRecord) -> bytes:
    _require_uint32(record.sequence, "sequence")
    _require_length(record.nonce, NONCE_SIZE, "nonce")
    _require_length(record.tag, TAG_SIZE, "authentication tag")
    return (
        struct.pack("!I", record.sequence)
        + record.nonce
        + struct.pack("!I", len(record.ciphertext))
        + record.ciphertext
        + record.tag
    )


def parse_data(payload: bytes) -> DataRecord:
    minimum_size = 4 + NONCE_SIZE + 4 + TAG_SIZE
    if len(payload) < minimum_size:
        raise ProtocolError("DATA payload is shorter than its fixed fields")
    sequence = struct.unpack("!I", payload[:4])[0]
    nonce = payload[4 : 4 + NONCE_SIZE]
    ciphertext_length = struct.unpack("!I", payload[4 + NONCE_SIZE : 8 + NONCE_SIZE])[0]
    ciphertext_start = 8 + NONCE_SIZE
    ciphertext_end = ciphertext_start + ciphertext_length
    if len(payload) != ciphertext_end + TAG_SIZE:
        raise ProtocolError("DATA ciphertext length does not match payload")
    return DataRecord(sequence, nonce, payload[ciphertext_start:ciphertext_end], payload[ciphertext_end:])


def derive_session_key(
    private_key: X25519PrivateKey, peer_public_bytes: bytes, session_id: bytes
) -> bytes:
    """Derive the protocol's 32-byte ChaCha20-Poly1305 key."""
    _require_length(peer_public_bytes, PUBLIC_KEY_SIZE, "peer public key")
    _require_length(session_id, SESSION_ID_SIZE, "session ID")
    shared_secret = private_key.exchange(X25519PublicKey.from_public_bytes(peer_public_bytes))
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=session_id, info=HKDF_INFO
    ).derive(shared_secret)


def associated_data(session_id: bytes, sequence: int) -> bytes:
    _require_length(session_id, SESSION_ID_SIZE, "session ID")
    _require_uint32(sequence, "sequence")
    return b"TEL1" + session_id + struct.pack("!I", sequence)


def encrypt_record(session_key: bytes, session_id: bytes, sequence: int, nonce: bytes, plaintext: bytes) -> DataRecord:
    _require_length(session_key, 32, "session key")
    _require_length(nonce, NONCE_SIZE, "nonce")
    encrypted = ChaCha20Poly1305(session_key).encrypt(nonce, plaintext, associated_data(session_id, sequence))
    return DataRecord(sequence, nonce, encrypted[:-TAG_SIZE], encrypted[-TAG_SIZE:])


def decrypt_record(session_key: bytes, session_id: bytes, record: DataRecord) -> bytes:
    _require_length(session_key, 32, "session key")
    return ChaCha20Poly1305(session_key).decrypt(
        record.nonce,
        record.ciphertext + record.tag,
        associated_data(session_id, record.sequence),
    )
