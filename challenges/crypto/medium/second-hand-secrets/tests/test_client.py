"""Tests for the one-shot telemetry capture client."""

from __future__ import annotations

import json
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

SOURCE_DIR = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SOURCE_DIR))

import client  # noqa: E402
import protocol  # noqa: E402


class MemoryConnection:
    def __init__(self, incoming: bytes) -> None:
        self.incoming = bytearray(incoming)
        self.written = bytearray()

    def recv(self, maximum: int) -> bytes:
        if not self.incoming:
            return b""
        result = bytes(self.incoming[:maximum])
        del self.incoming[:maximum]
        return result

    def sendall(self, value: bytes) -> None:
        self.written.extend(value)


class FakeHTTPResponse:
    status = 200

    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload

    def __enter__(self) -> "FakeHTTPResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        return json.dumps(self.payload).encode()


def public_bytes(private_key: X25519PrivateKey) -> bytes:
    return private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def decode_stream(stream: bytes) -> list[tuple[int, bytes]]:
    frames: list[tuple[int, bytes]] = []
    offset = 0
    while offset < len(stream):
        frame_length = struct.unpack("!I", stream[offset : offset + 4])[0]
        frames.append(protocol.decode_frame(stream[offset : offset + 4 + frame_length]))
        offset += 4 + frame_length
    return frames


class TelemetryClientTests(unittest.TestCase):
    def test_health_request_uses_configured_endpoint_and_decodes_json(self) -> None:
        application = client.TelemetryClient([], client.ClientConfig(host="gateway.test", health_port=18080))
        response = FakeHTTPResponse({"status": "ok", "uptime_s": 12})

        with patch("client.urlopen", return_value=response) as request:
            self.assertEqual(application.request_health(), {"status": "ok", "uptime_s": 12})

        request.assert_called_once_with("http://gateway.test:18080/health", timeout=5.0)

    def test_scripted_metrics_are_encrypted_sent_and_acknowledged(self) -> None:
        client_private = X25519PrivateKey.generate()
        server_private = X25519PrivateKey.generate()
        server_public = public_bytes(server_private)
        session_id = b"session-id-01234"
        metrics = [b"one\n", b"two\n", b"three\n", b"four\n", b"five\n"]
        client_public = public_bytes(client_private)
        session_key = protocol.derive_session_key(server_private, client_public, session_id)
        incoming = protocol.encode_frame(
            protocol.WELCOME, protocol.welcome_payload(session_id, server_public)
        ) + b"".join(
            protocol.encode_frame(protocol.ACK, protocol.ack_payload(sequence))
            for sequence in range(len(metrics))
        )
        connection = MemoryConnection(incoming)
        pauses: list[float] = []
        application = client.TelemetryClient(metrics, sleep=pauses.append)

        with patch.object(client.X25519PrivateKey, "generate", return_value=client_private), patch(
            "client.secrets.token_bytes", side_effect=[bytes([sequence]) * 12 for sequence in range(len(metrics))]
        ):
            application.run_telemetry(connection, queued_count=3)

        sent = decode_stream(bytes(connection.written))
        self.assertEqual(sent[0], (protocol.HELLO, client_public))
        self.assertEqual(len(sent), len(metrics) + 1)
        for sequence, metric in enumerate(metrics):
            frame_type, payload = sent[sequence + 1]
            self.assertEqual(frame_type, protocol.DATA)
            record = protocol.parse_data(payload)
            self.assertEqual(record.sequence, sequence)
            self.assertEqual(protocol.decrypt_record(session_key, session_id, record), metric)
        self.assertEqual(pauses, [0.005, 0.005])

    def test_run_uses_health_queue_depth(self) -> None:
        application = client.TelemetryClient([], sleep=lambda _seconds: None)
        connection = MagicMock()
        connection.__enter__.return_value = connection
        with patch.object(application, "request_health", return_value={"queue_depth": 3}), patch(
            "client.socket.create_connection", return_value=connection
        ), patch.object(application, "run_telemetry") as run_telemetry:
            application.run()
        run_telemetry.assert_called_once_with(connection, queued_count=3)

    def test_run_rejects_invalid_queue_depth(self) -> None:
        application = client.TelemetryClient([])
        for depth in (None, -1, True, "3"):
            with self.subTest(depth=depth), patch.object(
                application, "request_health", return_value={"queue_depth": depth}
            ), self.assertRaisesRegex(RuntimeError, "queue_depth"):
                application.run()

    def test_metric_records_include_the_flag_only_in_final_record(self) -> None:
        flag = "WPCTF{test_flag}"
        with patch("client.time.time_ns", side_effect=[10_000_000_000, 10_005_000_000, 10_010_000_000, 10_015_000_000]):
            records = list(client.metric_records(flag))

        self.assertEqual(len(records), 6)
        self.assertTrue(all(record.endswith(b"\n") for record in records))
        self.assertEqual([int(record.split()[-1]) for record in records], [7_000_000_000, 8_000_000_000, 9_000_000_000, 10_005_000_000, 10_010_000_000, 10_015_000_000])
        self.assertIn(b"queue_depth=3i", records[0])
        self.assertIn(b"queue_depth=0i", records[3])
        self.assertNotIn(flag.encode(), b"".join(records[:-1]))
        self.assertIn(f'provisioning_token="{flag}"'.encode(), records[-1])

    def test_metric_records_reject_multiline_flags(self) -> None:
        with self.assertRaises(ValueError):
            list(client.metric_records("one\ntwo"))


if __name__ == "__main__":
    unittest.main()
