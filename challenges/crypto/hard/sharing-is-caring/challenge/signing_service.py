"""Parameterized HTTP service for either share of the signing key."""

from __future__ import annotations

import argparse
import secrets
from typing import Any, Literal

from config import LAST_YEAR_TEAMS, SERVICE_PORTS, load_config
from flask import Flask, jsonify, request
from server import KeyStore, SessionNotFound, SessionStore
from share import (
    GENERATOR_ORDER,
    Block,
    add_points,
    block_hash,
    encode_point,
    encode_scalar,
    nonce_commitment,
    parse_point,
    parse_scalar,
    parse_winner_payload,
    partial_response,
    signing_challenge,
)

ValidatorName = Literal["a", "b"]


class ProtocolError(ValueError):
    """A malformed request at the signing protocol boundary."""


def _canonical_hex(value: Any, *, size: int, field: str) -> bytes:
    if not isinstance(value, str) or len(value) != size * 2:
        raise ProtocolError(f"{field} must be {size} bytes of hexadecimal")
    try:
        decoded = bytes.fromhex(value)
    except ValueError as exc:
        raise ProtocolError(f"{field} must be hexadecimal") from exc
    if decoded.hex() != value:
        raise ProtocolError(f"{field} must use lowercase hexadecimal")
    return decoded


def _block(value: Any) -> Block:
    if not isinstance(value, dict):
        raise ProtocolError("block must be an object")
    try:
        previous_hash = _canonical_hex(
            value["previous_hash"], size=32, field="previous_hash"
        )
        payload = value["payload"]
    except KeyError as exc:
        raise ProtocolError(f"block is missing {exc.args[0]}") from exc
    if not isinstance(payload, str):
        raise ProtocolError("payload must be a string")
    try:
        return Block(previous_hash, payload)
    except (TypeError, ValueError) as exc:
        raise ProtocolError(str(exc)) from exc


def _json_body() -> dict[str, Any]:
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ProtocolError("request body must be a JSON object")
    return body


class SigningService:
    """Serve one signing-key share selected by the startup configuration."""

    def __init__(self, database: str, validator: ValidatorName) -> None:
        if validator not in {"a", "b"}:
            raise ValueError("validator must be 'a' or 'b'")
        self.validator = validator
        keys = KeyStore(database).load_or_create()
        self.secret_key = keys.secret_a if validator == "a" else keys.secret_b
        self.public_key = keys.public_a if validator == "a" else keys.public_b
        self.verification_key = keys.verification_key
        self.sessions = SessionStore(database, namespace=f"signing-{validator}")
        self.winning_links = frozenset(
            (team.year, team.name) for team in LAST_YEAR_TEAMS
        )

    def start(self, block: Block) -> dict[str, str]:
        if self.validator == "a":
            winner = parse_winner_payload(block.payload)
            if winner is None or (winner.year, winner.winner) not in self.winning_links:
                raise PermissionError("validator A does not approve this team")
        nonce = secrets.randbelow(GENERATOR_ORDER - 1) + 1
        commitment = nonce_commitment(nonce)
        session = self.sessions.create(block_hash(block), nonce, commitment)
        response = {
            "session_id": session.session_id,
            "nonce_commitment": encode_point(commitment).hex(),
        }
        if self.validator == "b":
            response.update(
                X_B=encode_point(self.public_key).hex(),
                X=encode_point(self.verification_key).hex(),
            )
        return response

    def complete(self, session_id: str, block: Block, value: str) -> dict[str, str]:
        try:
            session = self.sessions.get(session_id)
        except SessionNotFound as exc:
            raise ProtocolError("unknown or consumed session") from exc
        if session.block_hash != block_hash(block):
            raise ProtocolError("block does not match the signing session")

        try:
            if self.validator == "a":
                commitment = parse_point(
                    _canonical_hex(value, size=33, field="nonce_commitment")
                )
                combined_nonce = add_points(session.nonce_commitment, commitment)
                if combined_nonce is None:
                    raise ProtocolError("combined nonce must not be the identity")
                challenge = signing_challenge(
                    self.verification_key, combined_nonce, block
                )
            else:
                challenge = parse_scalar(
                    _canonical_hex(value, size=32, field="challenge")
                )
            response = partial_response(self.secret_key, session.nonce_secret, challenge)
            self.sessions.finish(session_id, encode_scalar(response))
        except SessionNotFound as exc:
            raise ProtocolError("unknown or consumed session") from exc
        except (TypeError, ValueError) as exc:
            raise ProtocolError(str(exc)) from exc
        return {
            "challenge": encode_scalar(challenge).hex(),
            "response": encode_scalar(response).hex(),
        }

    def handover(self) -> dict[str, str]:
        if self.validator != "b":
            raise LookupError("only validator B has a handover endpoint")
        return {
            "x_b": encode_scalar(self.secret_key).hex(),
            "X_B": encode_point(self.public_key).hex(),
            "X": encode_point(self.verification_key).hex(),
        }


def create_app(service: SigningService) -> Flask:
    app = Flask(__name__)

    @app.get("/health")
    def health():
        return {"status": "ok", "service": f"signing-{service.validator}"}, 200

    @app.post("/sign/start")
    def start():
        try:
            body = _json_body()
            if service.validator == "b" and (
                "nonce" in body or "nonce_commitment" in body
            ):
                raise ProtocolError("B's nonce is an internal implementation detail")
            return jsonify(service.start(_block(body.get("block")))), 200
        except PermissionError as exc:
            return jsonify(error=str(exc)), 403
        except (ProtocolError, TypeError, ValueError) as exc:
            return jsonify(error=str(exc)), 400

    @app.post("/sign/complete")
    def complete():
        try:
            body = _json_body()
            session_id = body.get("session_id")
            if not isinstance(session_id, str) or not session_id:
                raise ProtocolError("session_id must be a non-empty string")
            field = "nonce_commitment" if service.validator == "a" else "challenge"
            value = body.get(field)
            if not isinstance(value, str):
                raise ProtocolError(f"{field} must be a hexadecimal string")
            return jsonify(
                service.complete(session_id, _block(body.get("block")), value)
            ), 200
        except (ProtocolError, TypeError, ValueError) as exc:
            return jsonify(error=str(exc)), 400

    @app.get("/handover")
    def handover():
        try:
            return jsonify(service.handover()), 200
        except LookupError:
            return jsonify(error="not found"), 404

    return app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--validator", choices=("a", "b"), required=True)
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    port = args.port or SERVICE_PORTS[f"signing_{args.validator}"]
    config = load_config()
    create_app(SigningService(config.database_path, args.validator)).run(
        host="127.0.0.1", port=port
    )


if __name__ == "__main__":
    main()
