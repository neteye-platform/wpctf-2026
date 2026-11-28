"""One-shot startup of the initial signed blockchain links.

Bootstrap deliberately has no HTTP endpoint. It talks to the UI and both
signing instances over their private loopback ports, then exits. The marker is written
only after the blockchain accepts the link, so a restart can safely retry an
interrupted bootstrap.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Protocol

import requests
from config import SERVICE_PORTS, ChallengeConfig, load_config
from server import BlockchainStore, KeyStore
from share import (
    Block,
    Signature,
    WinnerLink,
    add_points,
    combine_responses,
    encode_point,
    encode_scalar,
    parse_point,
    parse_scalar,
    signing_challenge,
    winner_payload,
)


class BootstrapError(RuntimeError):
    """The initial link could not be created or submitted."""


class BootstrapRequester(Protocol):
    def request(
        self, port: int, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]: ...


@dataclass(frozen=True, slots=True)
class BootstrapClient:
    """Small JSON client used only by the one-shot bootstrap process."""

    timeout: float = 2.0

    def request(
        self, port: int, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        method = "POST" if body is not None else "GET"
        try:
            response = requests.request(
                method,
                f"http://127.0.0.1:{port}{path}",
                json=body,
                timeout=self.timeout,
            )
            parsed = response.json()
            if not isinstance(parsed, dict):
                raise BootstrapError(f"{path} returned a non-object response")
            if not response.ok:
                raise BootstrapError(str(parsed.get("error", f"{path} failed")))
            return parsed
        except (requests.RequestException, ValueError) as exc:
            raise BootstrapError(f"request to {path} failed") from exc


def _block_json(block: Block) -> dict[str, Any]:
    return {"previous_hash": block.previous_hash.hex(), "payload": block.payload}


def _signature_json(signature: Signature) -> dict[str, str]:
    return {
        "c": encode_scalar(signature.c).hex(),
        "z": encode_scalar(signature.z).hex(),
    }


def _signed_link_payload(block: Block, signature: Signature) -> dict[str, Any]:
    return {"block": _block_json(block), "signature": _signature_json(signature)}


def _required_hex(body: dict[str, Any], field: str, size: int) -> bytes:
    value = body.get(field)
    if not isinstance(value, str) or len(value) != size * 2:
        raise BootstrapError(f"bootstrap response field {field} is invalid")
    try:
        decoded = bytes.fromhex(value)
    except ValueError as exc:
        raise BootstrapError(f"bootstrap response field {field} is invalid") from exc
    if decoded.hex() != value:
        raise BootstrapError(f"bootstrap response field {field} is not canonical")
    return decoded


def _wait_for_services(client: BootstrapRequester, attempts: int = 60) -> None:
    services = (
        (SERVICE_PORTS["ui"], "/internal/health"),
        (SERVICE_PORTS["signing_a"], "/health"),
        (SERVICE_PORTS["signing_b"], "/health"),
    )
    for _ in range(attempts):
        try:
            for port, path in services:
                client.request(port, path)
            return
        except BootstrapError:
            time.sleep(0.1)
    raise BootstrapError("local services did not become healthy")


def bootstrap_once(
    config: ChallengeConfig,
    *,
    client: BootstrapRequester | None = None,
    wait_for_services: bool = True,
) -> bool:
    """Create the 2023 and 2024 links exactly once."""

    client = client or BootstrapClient()
    key_store = KeyStore(config.database_path)
    keys = key_store.load_or_create()
    store = BlockchainStore(config.database_path, keys.verification_key)
    marker = "initial-last-year-link"
    if key_store.bootstrap_marked(marker):
        return False

    if wait_for_services:
        _wait_for_services(client)

    changed = False
    for team in sorted(config.last_year_teams, key=lambda item: item.year):
        if team.year >= 2025:
            continue
        block = Block(
            store.tip().block_hash,
            winner_payload(WinnerLink(team.year, team.name)),
        )
        existing = next(
            (
                entry
                for entry in store.iter_links()
                if entry.block == block and entry.signature is not None
            ),
            None,
        )
        if existing is not None:
            continue

        block_payload = {"block": _block_json(block)}
        a_start = client.request(
            SERVICE_PORTS["signing_a"], "/sign/start", block_payload
        )
        b_start = client.request(
            SERVICE_PORTS["signing_b"], "/sign/start", block_payload
        )
        a_commitment = parse_point(_required_hex(a_start, "nonce_commitment", 33))
        b_commitment = parse_point(_required_hex(b_start, "nonce_commitment", 33))
        combined_nonce = add_points(a_commitment, b_commitment)
        if combined_nonce is None:
            raise BootstrapError("combined bootstrap nonce is the identity")
        challenge = signing_challenge(keys.verification_key, combined_nonce, block)
        challenge_hex = encode_scalar(challenge).hex()

        a_complete = client.request(
            SERVICE_PORTS["signing_a"],
            "/sign/complete",
            {
                "session_id": a_start.get("session_id"),
                "block": _block_json(block),
                "nonce_commitment": encode_point(b_commitment).hex(),
            },
        )
        b_complete = client.request(
            SERVICE_PORTS["signing_b"],
            "/sign/complete",
            {
                "session_id": b_start.get("session_id"),
                "block": _block_json(block),
                "challenge": challenge_hex,
            },
        )
        response_a = parse_scalar(_required_hex(a_complete, "response", 32))
        response_b = parse_scalar(_required_hex(b_complete, "response", 32))
        signature = combine_responses(challenge, response_a, response_b)
        client.request(
            SERVICE_PORTS["ui"],
            "/internal/append",
            _signed_link_payload(block, signature),
        )
        changed = True
    key_store.mark_bootstrap(marker, time.time())
    return changed


def main() -> None:
    bootstrap_once(load_config())


if __name__ == "__main__":
    main()
