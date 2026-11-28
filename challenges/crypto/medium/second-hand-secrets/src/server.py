"""telemetryd server used when generating the challenge capture."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import socketserver
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Final

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from bootclock import XorShift64Star
from protocol import (
    ACK,
    DATA,
    HELLO,
    PUBLIC_KEY_SIZE,
    ProtocolError,
    ack_payload,
    data_payload,
    decrypt_record,
    derive_session_key,
    encode_frame,
    parse_data,
    parse_hello,
    read_frame,
    welcome_payload,
    WELCOME,
)

INITIAL_QUEUE_DEPTH: Final = 3


@dataclass(frozen=True)
class ServerConfig:
    host: str = "0.0.0.0"
    health_port: int = 8080
    telemetry_port: int = 7000


class TelemetryServer:
    """A minimal telemetryd service with the legacy process-lifetime key.

    ``expected_metrics`` is consumed once, in order, as authenticated DATA
    records arrive.  Pass an iterator to script the generation run, or ``None``
    to accept any authenticated metric.  Capture generation intentionally uses
    one client session per server process, so a single iterator is the desired
    ownership model.
    """

    def __init__(
        self,
        expected_metrics: Iterator[bytes] | None = None,
        config: ServerConfig = ServerConfig(),
        *,
        boot_epoch_ms: int | None = None,
    ) -> None:
        self.config = config
        self.expected_metrics = expected_metrics
        self._metrics_lock = threading.Lock()
        self.queue_depth = INITIAL_QUEUE_DEPTH
        self.boot_epoch_ms = (
            time.time_ns() // 1_000_000 if boot_epoch_ms is None else boot_epoch_ms
        )
        legacy_rng = XorShift64Star(self.boot_epoch_ms)
        self.private_key_input = legacy_rng.bytes(32)
        self.private_key = X25519PrivateKey.from_private_bytes(self.private_key_input)
        self.public_key = self.private_key.public_key().public_bytes(
            Encoding.Raw, PublicFormat.Raw
        )

    def health_payload(self) -> dict[str, object]:
        now_ms = time.time_ns() // 1_000_000
        uptime_s = max(0, (now_ms - self.boot_epoch_ms) // 1_000)
        return {
            "status": "ok",
            "service": "telemetryd",
            "version": "2.4.7",
            "uptime_s": uptime_s,
            "pid": 1847,
            "region": "",
            "queue_depth": self.queue_depth,
            "build": "2026.09.18-rc3",
        }

    def _accept_metric(self, plaintext: bytes) -> None:
        with self._metrics_lock:
            if self.expected_metrics is not None:
                try:
                    expected = next(self.expected_metrics)
                except StopIteration as error:
                    raise ProtocolError("received more metrics than the scripted sequence") from error
                if plaintext != expected:
                    raise ProtocolError("received metric differs from the scripted sequence")
            self.queue_depth = max(0, self.queue_depth - 1)

    def handle_telemetry_connection(self, connection: socket.socket) -> None:
        """Serve one blocking TCP telemetry connection until the peer closes it."""
        frame_type, payload = read_frame(connection)
        if frame_type != HELLO:
            raise ProtocolError("first telemetry frame must be HELLO")
        client_public = parse_hello(payload)
        if len(client_public) != PUBLIC_KEY_SIZE:
            raise ProtocolError("invalid client public key")

        session_id = secrets.token_bytes(16)
        connection.sendall(
            encode_frame(WELCOME, welcome_payload(session_id, self.public_key))
        )
        session_key = derive_session_key(self.private_key, client_public, session_id)

        while True:
            try:
                frame_type, payload = read_frame(connection)
            except EOFError:
                return
            if frame_type != DATA:
                raise ProtocolError("only DATA frames may follow WELCOME")
            record = parse_data(payload)
            plaintext = decrypt_record(session_key, session_id, record)
            self._accept_metric(plaintext)
            connection.sendall(encode_frame(ACK, ack_payload(record.sequence)))


class _HealthHandler(BaseHTTPRequestHandler):
    server: "HealthHTTPServer"

    def do_GET(self) -> None:  # noqa: N802 - required stdlib handler name
        if self.path != "/health":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        body = json.dumps(self.server.application.health_payload()).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *_args: object) -> None:
        """Keep capture-generation output free of HTTP access-log noise."""


class HealthHTTPServer(ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], application: TelemetryServer) -> None:
        super().__init__(address, _HealthHandler)
        self.application = application


class _TelemetryHandler(socketserver.BaseRequestHandler):
    server: "TelemetryTCPServer"

    def handle(self) -> None:
        try:
            self.server.application.handle_telemetry_connection(self.request)
        except (EOFError, OSError, ProtocolError):
            # Invalid/incomplete sessions are intentionally silent; the client
            # observes the closed stream and valid capture traffic remains clean.
            return


class TelemetryTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address: tuple[str, int], application: TelemetryServer) -> None:
        super().__init__(address, _TelemetryHandler)
        self.application = application


def serve(application: TelemetryServer) -> None:
    """Run HTTP health and telemetry listeners until interrupted."""
    health = HealthHTTPServer((application.config.host, application.config.health_port), application)
    telemetry = TelemetryTCPServer(
        (application.config.host, application.config.telemetry_port), application
    )
    telemetry_thread = threading.Thread(target=telemetry.serve_forever, daemon=True)
    telemetry_thread.start()
    try:
        health.serve_forever()
    finally:
        health.shutdown()
        telemetry.shutdown()
        health.server_close()
        telemetry.server_close()


def metric_file(path: str) -> Iterator[bytes]:
    """Yield newline-preserving metric records from a UTF-8 fixture file."""
    with open(path, "rb") as metrics:
        yield from metrics.readlines()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the telemetryd capture server")
    parser.add_argument(
        "--metrics-file",
        help="optional newline-delimited metric fixture to validate in order",
    )
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--health-port", type=int, default=8080)
    parser.add_argument("--telemetry-port", type=int, default=7000)
    args = parser.parse_args()
    config = ServerConfig(
        host=args.host,
        health_port=args.health_port,
        telemetry_port=args.telemetry_port,
    )
    startup_time_ms = os.environ.get("STARTUP_TIME_MS")
    boot_epoch_ms = None
    if startup_time_ms:
        try:
            boot_epoch_ms = int(startup_time_ms)
        except ValueError:
            parser.error("STARTUP_TIME_MS must be a Unix epoch timestamp in milliseconds")
        if not 0 < boot_epoch_ms <= time.time_ns() // 1_000_000:
            parser.error("STARTUP_TIME_MS must be positive and not in the future")
    expected_metrics = metric_file(args.metrics_file) if args.metrics_file else None
    serve(TelemetryServer(expected_metrics, config, boot_epoch_ms=boot_epoch_ms))


if __name__ == "__main__":
    main()
