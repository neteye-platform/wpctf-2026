"""Regression tests for the documented telemetryd v1 wire protocol."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

SOURCE_DIR = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SOURCE_DIR))

import protocol  # noqa: E402


def public_bytes(private_key: X25519PrivateKey) -> bytes:
    return private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


class FragmentedSocket:
    """Minimal blocking-socket stand-in returning deliberately short reads."""

    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = chunks

    def recv(self, maximum: int) -> bytes:
        if not self.chunks:
            return b""
        chunk = self.chunks[0]
        if len(chunk) <= maximum:
            return self.chunks.pop(0)
        self.chunks[0] = chunk[maximum:]
        return chunk[:maximum]


class FrameTests(unittest.TestCase):
    def test_frame_round_trip(self) -> None:
        frame = protocol.encode_frame(protocol.HELLO, b"a" * 32)

        self.assertEqual(protocol.decode_frame(frame), (protocol.HELLO, b"a" * 32))

    def test_frame_length_includes_type_but_not_length_prefix(self) -> None:
        frame = protocol.encode_frame(protocol.ACK, b"\x00\x00\x00\x07")

        self.assertEqual(frame[:4], b"\x00\x00\x00\x05")
        self.assertEqual(frame[4], protocol.ACK)

    def test_fragmented_socket_frame_is_reassembled(self) -> None:
        frame = protocol.encode_frame(protocol.ACK, protocol.ack_payload(99))
        receiver = FragmentedSocket([frame[:2], frame[2:6], frame[6:]])

        self.assertEqual(protocol.read_frame(receiver), (protocol.ACK, protocol.ack_payload(99)))

    def test_decode_rejects_inconsistent_length(self) -> None:
        with self.assertRaises(protocol.ProtocolError):
            protocol.decode_frame(b"\x00\x00\x00\x02\x04")

    def test_decode_rejects_zero_length(self) -> None:
        with self.assertRaises(protocol.ProtocolError):
            protocol.decode_frame(b"\x00\x00\x00\x00\x04")


class PayloadTests(unittest.TestCase):
    def test_hello_and_welcome_round_trip(self) -> None:
        client_public = b"c" * protocol.PUBLIC_KEY_SIZE
        session_id = b"s" * protocol.SESSION_ID_SIZE
        server_public = b"p" * protocol.PUBLIC_KEY_SIZE

        self.assertEqual(protocol.parse_hello(protocol.hello_payload(client_public)), client_public)
        self.assertEqual(
            protocol.parse_welcome(protocol.welcome_payload(session_id, server_public)),
            (session_id, server_public),
        )

    def test_data_round_trip_preserves_empty_ciphertext(self) -> None:
        record = protocol.DataRecord(0, b"n" * 12, b"", b"t" * 16)

        self.assertEqual(protocol.parse_data(protocol.data_payload(record)), record)

    def test_data_rejects_mismatched_ciphertext_length(self) -> None:
        payload = b"\x00\x00\x00\x01" + b"n" * 12 + b"\x00\x00\x00\x02" + b"x" + b"t" * 16

        with self.assertRaises(protocol.ProtocolError):
            protocol.parse_data(payload)

    def test_ack_round_trip_and_range_check(self) -> None:
        self.assertEqual(protocol.parse_ack(protocol.ack_payload(0xFFFF_FFFF)), 0xFFFF_FFFF)
        with self.assertRaises(protocol.ProtocolError):
            protocol.ack_payload(0x1_0000_0000)


class CryptographyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client_private = X25519PrivateKey.generate()
        self.server_private = X25519PrivateKey.generate()
        self.client_public = public_bytes(self.client_private)
        self.server_public = public_bytes(self.server_private)
        self.session_id = bytes(range(protocol.SESSION_ID_SIZE))

    def test_both_sides_derive_identical_session_keys(self) -> None:
        client_key = protocol.derive_session_key(
            self.client_private, self.server_public, self.session_id
        )
        server_key = protocol.derive_session_key(
            self.server_private, self.client_public, self.session_id
        )

        self.assertEqual(client_key, server_key)
        self.assertEqual(len(client_key), 32)

    def test_record_round_trip(self) -> None:
        session_key = protocol.derive_session_key(
            self.client_private, self.server_public, self.session_id
        )
        plaintext = b"system,host=field-gateway-17 cpu_pct=17.2 1789733212000000000\n"
        record = protocol.encrypt_record(session_key, self.session_id, 42, os.urandom(12), plaintext)

        self.assertEqual(protocol.decrypt_record(session_key, self.session_id, record), plaintext)

    def test_decryption_rejects_wrong_sequence_aad(self) -> None:
        session_key = protocol.derive_session_key(
            self.client_private, self.server_public, self.session_id
        )
        record = protocol.encrypt_record(session_key, self.session_id, 1, os.urandom(12), b"metric\n")
        altered_record = protocol.DataRecord(2, record.nonce, record.ciphertext, record.tag)

        with self.assertRaises(InvalidTag):
            protocol.decrypt_record(session_key, self.session_id, altered_record)


if __name__ == "__main__":
    unittest.main()
