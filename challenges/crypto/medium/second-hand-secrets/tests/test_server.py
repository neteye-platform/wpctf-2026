"""Tests for telemetryd server behavior that do not require bound TCP ports."""

from __future__ import annotations

import json
import sys
import unittest
from contextlib import redirect_stderr
from io import BytesIO, StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

SOURCE_DIR = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SOURCE_DIR))

import protocol  # noqa: E402
import server  # noqa: E402


class FragmentedConnection:
    """Socket-shaped fixture that supports short reads and captures writes."""

    def __init__(self, incoming: bytes, split_at: tuple[int, ...]) -> None:
        self.chunks: list[bytes] = []
        position = 0
        for split in split_at:
            self.chunks.append(incoming[position:split])
            position = split
        self.chunks.append(incoming[position:])
        self.written = bytearray()

    def recv(self, maximum: int) -> bytes:
        if not self.chunks:
            return b""
        chunk = self.chunks[0]
        if len(chunk) <= maximum:
            return self.chunks.pop(0)
        self.chunks[0] = chunk[maximum:]
        return chunk[:maximum]

    def sendall(self, value: bytes) -> None:
        self.written.extend(value)


def public_bytes(private_key: X25519PrivateKey) -> bytes:
    return private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


class TelemetryServerTests(unittest.TestCase):
    def test_boot_timestamp_drives_legacy_key_input(self) -> None:
        application = server.TelemetryServer(boot_epoch_ms=1_789_733_212_345)

        self.assertEqual(application.boot_epoch_ms, 1_789_733_212_345)
        self.assertEqual(len(application.private_key_input), 32)
        self.assertEqual(len(application.public_key), 32)

    def test_startup_time_env_sets_key_seed_and_uptime(self) -> None:
        startup_ms = 1_789_733_212_345
        with patch.dict("server.os.environ", {"STARTUP_TIME_MS": str(startup_ms)}), patch(
            "server.time.time_ns", return_value=(startup_ms + 10_814_345) * 1_000_000
        ), patch("sys.argv", ["server.py"]), patch("server.serve") as serve:
            server.main()
            application = serve.call_args.args[0]
            self.assertEqual(application.boot_epoch_ms, startup_ms)
            self.assertEqual(application.private_key_input, server.XorShift64Star(startup_ms).bytes(32))
            self.assertEqual(application.health_payload()["uptime_s"], 10_814)

    def test_startup_time_env_rejects_invalid_or_future_values(self) -> None:
        for value in ("not-a-timestamp", "-1", "1789733212346"):
            with self.subTest(value=value), patch.dict("server.os.environ", {"STARTUP_TIME_MS": value}), patch(
                "server.time.time_ns", return_value=1_789_733_212_345 * 1_000_000
            ), patch("sys.argv", ["server.py"]), patch("server.serve") as serve, redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                server.main()
            serve.assert_not_called()

    def test_health_endpoint_returns_public_status_json(self) -> None:
        application = server.TelemetryServer(boot_epoch_ms=1_789_733_212_345)
        handler = object.__new__(server._HealthHandler)
        handler.path = "/health"
        handler.server = SimpleNamespace(application=application)
        handler.wfile = BytesIO()
        handler.send_response = unittest.mock.MagicMock()
        handler.send_header = unittest.mock.MagicMock()
        handler.end_headers = unittest.mock.MagicMock()

        handler.do_GET()

        payload = json.loads(handler.wfile.getvalue())

        handler.send_response.assert_called_once_with(200)
        self.assertIn(unittest.mock.call("Content-Type", "application/json"), handler.send_header.call_args_list)
        self.assertEqual(payload["version"], "2.4.7")
        self.assertEqual(payload["queue_depth"], 3)
        self.assertEqual(payload["region"], "")
        self.assertNotIn("startup_profile", payload)
        self.assertNotIn("release_notes", payload)
        self.assertNotIn("private_key", payload)
        self.assertNotIn("boot_epoch_ms", payload)

    def test_health_endpoint_returns_not_found_for_other_paths(self) -> None:
        application = server.TelemetryServer(boot_epoch_ms=1)
        handler = object.__new__(server._HealthHandler)
        handler.path = "/unknown"
        handler.server = SimpleNamespace(application=application)
        handler.send_error = unittest.mock.MagicMock()

        handler.do_GET()

        handler.send_error.assert_called_once_with(404)

    def test_connection_consumes_scripted_metrics_and_acks_them(self) -> None:
        client_private = X25519PrivateKey.generate()
        client_public = public_bytes(client_private)
        session_id = b"session-id-01234"
        metric = b"system,host=field-gateway-17 cpu_pct=17.2 1789733212000000000\n"
        application = server.TelemetryServer(iter([metric]), boot_epoch_ms=1_789_733_212_345)
        session_key = protocol.derive_session_key(client_private, application.public_key, session_id)
        record = protocol.encrypt_record(session_key, session_id, 7, b"n" * 12, metric)
        incoming = (
            protocol.encode_frame(protocol.HELLO, protocol.hello_payload(client_public))
            + protocol.encode_frame(protocol.DATA, protocol.data_payload(record))
        )
        connection = FragmentedConnection(incoming, (2, 9, 47))

        with patch("server.secrets.token_bytes", return_value=session_id):
            application.handle_telemetry_connection(connection)

        welcome_size = 4 + 1 + protocol.SESSION_ID_SIZE + protocol.PUBLIC_KEY_SIZE
        frame_type, welcome = protocol.decode_frame(bytes(connection.written[:welcome_size]))
        self.assertEqual(frame_type, protocol.WELCOME)
        self.assertEqual(protocol.parse_welcome(welcome), (session_id, application.public_key))
        self.assertEqual(
            protocol.decode_frame(bytes(connection.written[welcome_size:])),
            (protocol.ACK, protocol.ack_payload(7)),
        )
        self.assertEqual(application.health_payload()["queue_depth"], 2)

    def test_connection_rejects_unexpected_scripted_metric(self) -> None:
        application = server.TelemetryServer(iter([b"expected\n"]), boot_epoch_ms=1)

        with self.assertRaises(protocol.ProtocolError):
            application._accept_metric(b"received\n")
        self.assertEqual(application.health_payload()["queue_depth"], 3)


if __name__ == "__main__":
    unittest.main()
