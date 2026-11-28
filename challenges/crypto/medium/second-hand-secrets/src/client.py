"""One-shot field-gateway client used for challenge capture generation."""

from __future__ import annotations

import argparse
import json
import secrets
import socket
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from urllib.request import urlopen

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from protocol import (
    ACK,
    DATA,
    HELLO,
    WELCOME,
    ack_payload,
    data_payload,
    derive_session_key,
    encode_frame,
    encrypt_record,
    hello_payload,
    parse_ack,
    parse_welcome,
    read_frame,
)


@dataclass(frozen=True)
class ClientConfig:
    host: str = "127.0.0.1"
    health_port: int = 8080
    telemetry_port: int = 7000
    health_path: str = "/health"
    connect_timeout_s: float = 5.0
    health_to_telemetry_delay_s: float = 0.2
    metric_delay_s: float = 0.005

    @property
    def health_url(self) -> str:
        return f"http://{self.host}:{self.health_port}{self.health_path}"


class TelemetryClient:
    """A one-session client that sends each supplied metric in iterator order."""

    def __init__(
        self,
        metrics: Iterable[bytes],
        config: ClientConfig = ClientConfig(),
        *,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.metrics = metrics
        self.config = config
        self.sleep = sleep

    def request_health(self) -> dict[str, object]:
        """Perform the ordinary HTTP health request recorded in the PCAP."""
        with urlopen(self.config.health_url, timeout=self.config.connect_timeout_s) as response:  # noqa: S310 - fixed local capture endpoint
            if response.status != 200:
                raise RuntimeError(f"health endpoint returned HTTP {response.status}")
            payload = json.loads(response.read())
        if not isinstance(payload, dict):
            raise RuntimeError("health endpoint did not return a JSON object")
        return payload

    def run_telemetry(self, connection: socket.socket, queued_count: int = 0) -> None:
        """Send queued records first, then pace the remaining metric records."""
        client_private = X25519PrivateKey.generate()
        client_public = client_private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        connection.sendall(encode_frame(HELLO, hello_payload(client_public)))

        frame_type, payload = read_frame(connection)
        if frame_type != WELCOME:
            raise RuntimeError("server did not reply to HELLO with WELCOME")
        session_id, server_public = parse_welcome(payload)
        session_key = derive_session_key(client_private, server_public, session_id)

        for sequence, metric in enumerate(self.metrics):
            if sequence and sequence >= queued_count:
                self.sleep(self.config.metric_delay_s)
            if not isinstance(metric, bytes):
                raise TypeError("metrics must yield bytes")
            record = encrypt_record(
                session_key,
                session_id,
                sequence,
                secrets.token_bytes(12),
                metric,
            )
            connection.sendall(encode_frame(DATA, data_payload(record)))
            frame_type, payload = read_frame(connection)
            if frame_type != ACK or parse_ack(payload) != sequence:
                raise RuntimeError(f"server did not acknowledge metric sequence {sequence}")

    def run(self) -> None:
        health = self.request_health()
        queue_depth = health.get("queue_depth")
        if type(queue_depth) is not int or queue_depth < 0:
            raise RuntimeError("health endpoint did not report a nonnegative queue_depth")
        self.sleep(self.config.health_to_telemetry_delay_s)
        with socket.create_connection(
            (self.config.host, self.config.telemetry_port),
            timeout=self.config.connect_timeout_s,
        ) as connection:
            self.run_telemetry(connection, queued_count=queue_depth)


def metric_records(flag: str) -> Iterator[bytes]:
    """Yield three queued samples followed by three live InfluxDB records."""
    if not flag or "\n" in flag or "\r" in flag:
        raise ValueError("flag must be one non-empty line without a line ending")
    now_ns = time.time_ns()
    yield f"system,host=field-gateway-17,region=lab-west cpu_pct=17.2,memory_pct=63.8,queue_depth=3i {now_ns - 3_000_000_000}\n".encode()
    yield f"network,host=field-gateway-17,iface=eth0 rx_bytes=8312291i,tx_bytes=1229910i {now_ns - 2_000_000_000}\n".encode()
    yield f"storage,host=field-gateway-17,mount=/data used_pct=44.8,free_bytes=8052090880i {now_ns - 1_000_000_000}\n".encode()
    yield f"system,host=field-gateway-17,region=lab-west cpu_pct=16.8,memory_pct=63.9,queue_depth=0i {time.time_ns()}\n".encode()
    yield f"network,host=field-gateway-17,iface=eth0 rx_bytes=8313452i,tx_bytes=1230157i {time.time_ns()}\n".encode()
    yield (
        "provisioning,host=field-gateway-17,stage=finalize "
        f'provisioning_token="{flag}" {time.time_ns()}\n'
    ).encode("utf-8")


def read_flag(path: str) -> str:
    with open(path, encoding="utf-8") as flag_file:
        value = flag_file.read()
    if not value.endswith("\n"):
        raise ValueError("flag file must end with a newline")
    return value.removesuffix("\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the field-gateway telemetry client")
    parser.add_argument("--flag-file", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--health-port", type=int, default=8080)
    parser.add_argument("--telemetry-port", type=int, default=7000)
    args = parser.parse_args()
    config = ClientConfig(
        host=args.host,
        health_port=args.health_port,
        telemetry_port=args.telemetry_port,
    )
    TelemetryClient(metric_records(read_flag(args.flag_file)), config).run()


if __name__ == "__main__":
    main()
