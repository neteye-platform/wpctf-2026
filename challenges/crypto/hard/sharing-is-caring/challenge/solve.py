"""Solve Sharing Is Caring through the public participant API.

Usage:

    python3 challenge/solve.py http://challenge:8080

The team name is intentionally fixed in this developer-side solver.  The
participant archive contains only ``sign.py``; this file must not be included
in the challenge zip.
"""

from __future__ import annotations
from orca.guilabels import PROGRESS_BARS

import argparse
import json
import secrets
from dataclasses import dataclass

import requests
from config import LAST_YEAR_TEAMS
from share import (
    GENERATOR_ORDER,
    Block,
    Signature,
    add_points,
    block_hash,
    encode_point,
    encode_scalar,
    multiply_point,
    nonce_commitment,
    parse_point,
    parse_scalar,
    partial_response,
    signing_challenge,
    verify_signature,
)
from share.winners import WinnerLink, winner_payload

PROGRESS_BAR_LENGTH = 50

SESSION_COUNT = 257
TEAM_NAME = "my-team"
B_PRIVATE_KEY = int(
    "3a4f8c2d1e9076b5a4938271605f4e3d2c1b0a9988776655443322110fedcba9", 16
)
LAST_YEAR_WINNER = next(team for team in LAST_YEAR_TEAMS if team.year == 2025)


@dataclass(frozen=True)
class Session:
    session_id: str
    block: Block
    commitment_a: object
    nonce_b: tuple[int, int]
    commitment_b: tuple[object, object]
    challenges: tuple[int, int]


def _block_json(block: Block) -> dict[str, str]:
    return {"previous_hash": block.previous_hash.hex(), "payload": block.payload}


def _signature_json(signature: Signature) -> dict[str, str]:
    return {
        "c": encode_scalar(signature.c).hex(),
        "z": encode_scalar(signature.z).hex(),
    }


def _request(
    client: requests.Session,
    method: str,
    url: str,
    **kwargs,
) -> dict:
    response = client.request(method, url, **kwargs)
    try:
        body = response.json()
    except ValueError as exc:
        raise RuntimeError(f"{method} {url} returned invalid JSON") from exc
    if not response.ok:
        raise RuntimeError(body.get("error", f"{method} {url} failed"))
    return body


def _random_scalar() -> int:
    return secrets.randbelow(GENERATOR_ORDER - 1) + 1


def solve(base_url: str) -> dict:
    base_url = base_url.rstrip("/")
    client = requests.Session()

    state = _request(client, "GET", f"{base_url}/api/state")
    if not state.get("chain"):
        raise RuntimeError("the blockchain is empty")
    verification_key = parse_point(bytes.fromhex(state["verification_key"]))
    tip = state["chain"][-1]

    winning_block = Block(
        bytes.fromhex(tip["block_hash"]),
        winner_payload(WinnerLink(LAST_YEAR_WINNER.year, LAST_YEAR_WINNER.name)),
    )
    forged_block = Block(
        block_hash(winning_block), winner_payload(WinnerLink(2026, TEAM_NAME))
    )

    sessions: list[Session] = []
    for i in range(SESSION_COUNT):
        progress = (i * PROGRESS_BAR_LENGTH) // SESSION_COUNT
        remaining = PROGRESS_BAR_LENGTH - progress
        print(f"\rOpening Session [{'=' * progress}{' ' * remaining}] ({i}/{SESSION_COUNT})", end='')

        started = _request(
            client,
            "POST",
            f"{base_url}/api/sign/start",
            json={"block": _block_json(winning_block)},
        )
        commitment_a = parse_point(bytes.fromhex(started["nonce_commitment"]))
        nonce_b = (_random_scalar(), _random_scalar())
        commitment_b = (nonce_commitment(nonce_b[0]), nonce_commitment(nonce_b[1]))
        combined_nonces = (
            add_points(commitment_a, commitment_b[0]),
            add_points(commitment_a, commitment_b[1]),
        )
        if combined_nonces[0] is None or combined_nonces[1] is None:
            raise RuntimeError("a combined nonce was the identity; retry")
        challenges = tuple(
            signing_challenge(verification_key, combined_nonce, winning_block)
            for combined_nonce in combined_nonces
        )
        if challenges[0] == challenges[1]:
            raise RuntimeError("equal branch challenges; retry")
        sessions.append(
            Session(
                started["session_id"],
                winning_block,
                commitment_a,
                nonce_b,
                commitment_b,
                challenges,
            )
        )

    print(f'\nOpened {SESSION_COUNT} requests. Calculating the commitments.')
    coefficients: list[int] = []
    constant = 0
    for index, session in enumerate(sessions):
        c_zero, c_one = session.challenges
        inverse_difference = pow(
            (c_one - c_zero) % GENERATOR_ORDER, -1, GENERATOR_ORDER
        )
        weight = pow(2, index, GENERATOR_ORDER)
        coefficients.append(weight * inverse_difference % GENERATOR_ORDER)
        constant = (constant - weight * c_zero * inverse_difference) % GENERATOR_ORDER


    target_nonce = None
    for session, coefficient in zip(sessions, coefficients):
        target_nonce = add_points(
            target_nonce, multiply_point(session.commitment_a, coefficient)
        )
    if target_nonce is None:
        raise RuntimeError("the forged nonce was the identity; retry")
    target_challenge = signing_challenge(verification_key, target_nonce, forged_block)
    selected_value = (target_challenge + constant) % GENERATOR_ORDER
    selected_bits = [(selected_value >> index) & 1 for index in range(SESSION_COUNT)]

    print('Calculated the commitments.')
    response_a_sum = 0
    winning_signature: Signature | None = None
    for index, (session, coefficient, branch) in enumerate(
        zip(sessions, coefficients, selected_bits)
    ):
        progress = (index * PROGRESS_BAR_LENGTH) // SESSION_COUNT
        remaining = PROGRESS_BAR_LENGTH - progress
        print(f"\rSigning Session [{'=' * progress}{' ' * remaining}] ({index}/{SESSION_COUNT})", end='')

        challenge = session.challenges[branch]
        completed = _request(
            client,
            "POST",
            f"{base_url}/api/sign/complete",
            json={
                "session_id": session.session_id,
                "block": _block_json(session.block),
                "nonce_commitment": encode_point(session.commitment_b[branch]).hex(),
            },
        )
        response_a = parse_scalar(bytes.fromhex(completed["response"]))
        response_b = partial_response(B_PRIVATE_KEY, session.nonce_b[branch], challenge)
        response_a_sum = (response_a_sum + coefficient * response_a) % GENERATOR_ORDER
        if index == 0:
            winning_signature = Signature(
                challenge, (response_a + response_b) % GENERATOR_ORDER
            )

    if winning_signature is None or not verify_signature(
        verification_key, winning_block, winning_signature
    ):
        raise RuntimeError("the 2025 signature did not verify")
    _request(
        client,
        "POST",
        f"{base_url}/api/append",
        json={
            "block": _block_json(winning_block),
            "signature": _signature_json(winning_signature),
        },
    )

    forged_signature = Signature(
        target_challenge,
        (response_a_sum + target_challenge * B_PRIVATE_KEY) % GENERATOR_ORDER,
    )
    if not verify_signature(verification_key, forged_block, forged_signature):
        raise RuntimeError("refusing to print a forged link that does not verify")

    result = {
        "block": _block_json(forged_block),
        "signature": _signature_json(forged_signature),
    }
    result.update(_request(client, "POST", f"{base_url}/api/append", json=result))
    print()
    print(json.dumps(result, indent=4))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url")
    args = parser.parse_args()
    solve(args.base_url)


if __name__ == "__main__":
    main()
