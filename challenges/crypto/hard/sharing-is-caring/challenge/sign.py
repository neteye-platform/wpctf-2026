"""Obtain an honest signature for an approved winner block."""

from __future__ import annotations

import argparse
import json
import secrets

import requests
from share.secp256k1 import (
    GENERATOR_ORDER,
    add_points,
    encode_point,
    encode_scalar,
    parse_point,
    parse_scalar,
)
from share.serialization import Block, Signature
from share.signing import (
    combine_responses,
    nonce_commitment,
    partial_response,
    signing_challenge,
    verify_signature,
)
from share.winners import WinnerLink, winner_payload

B_PRIVATE_KEY = int(
    "3a4f8c2d1e9076b5a4938271605f4e3d2c1b0a9988776655443322110fedcba9", 16
)


def block_json(block: Block) -> dict[str, str]:
    return {"previous_hash": block.previous_hash.hex(), "payload": block.payload}


def signature_json(signature: Signature) -> dict[str, str]:
    return {
        "c": encode_scalar(signature.c).hex(),
        "z": encode_scalar(signature.z).hex(),
    }


def request_json(
    session: requests.Session, url: str, method: str = "get", **kwargs
) -> dict:
    response = getattr(session, method)(url, **kwargs)
    try:
        body = response.json()
    except ValueError as exc:
        raise RuntimeError(f"{method.upper()} {url} returned invalid JSON") from exc
    if not response.ok:
        raise RuntimeError(body.get("error", f"{method.upper()} {url} failed"))
    return body


def run(base_url: str, year: int, winner: str, submit: bool) -> dict:
    session = requests.Session()
    base_url = base_url.rstrip("/")
    state = request_json(session, f"{base_url}/api/state")
    tip = state["chain"][-1]
    block = Block(
        bytes.fromhex(tip["block_hash"]), winner_payload(WinnerLink(year, winner))
    )

    started = request_json(
        session,
        f"{base_url}/api/sign/start",
        "post",
        json={"block": block_json(block)},
    )
    nonce_b = secrets.randbelow(GENERATOR_ORDER - 1) + 1
    commitment_b = nonce_commitment(nonce_b)
    verification_key = parse_point(bytes.fromhex(state["verification_key"]))
    commitment_a = parse_point(bytes.fromhex(started["nonce_commitment"]))
    combined_nonce = add_points(commitment_a, commitment_b)
    if combined_nonce is None:
        raise RuntimeError("combined nonce is the identity; retry")
    challenge = signing_challenge(verification_key, combined_nonce, block)

    completed = request_json(
        session,
        f"{base_url}/api/sign/complete",
        "post",
        json={
            "session_id": started["session_id"],
            "block": block_json(block),
            "nonce_commitment": encode_point(commitment_b).hex(),
        },
    )
    response_a = parse_scalar(bytes.fromhex(completed["response"]))
    response_b = partial_response(B_PRIVATE_KEY, nonce_b, challenge)
    signature = combine_responses(challenge, response_a, response_b)
    if not verify_signature(verification_key, block, signature):
        raise RuntimeError("locally generated signature does not verify")

    result = {"block": block_json(block), "signature": signature_json(signature)}
    if submit:
        result.update(
            request_json(session, f"{base_url}/api/append", "post", json=result)
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("year", type=int)
    parser.add_argument("winner")
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--print-only", action="store_true")
    args = parser.parse_args()
    print(
        json.dumps(
            run(args.url, args.year, args.winner, not args.print_only),
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
