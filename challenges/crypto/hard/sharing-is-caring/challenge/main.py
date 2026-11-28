"""Blockchain and user-facing UI service."""

import os
from pathlib import Path

from config import load_config
from flask import Flask, jsonify, render_template, request
from server import BlockchainError, BlockchainStore, KeyStore
from share import (
    Block,
    Signature,
    encode_point,
    encode_scalar,
    parse_scalar,
    parse_winner_payload,
    verify_signature,
)

CHALLENGE_DIR = Path(__file__).resolve().parent

app = Flask(
    __name__,
    static_folder=str(CHALLENGE_DIR / "assets"),
    static_url_path="",
    template_folder=str(CHALLENGE_DIR / "templates"),
)
app.config["SECRET_KEY"] = os.environ.get("FLASK_SESSION_KEY", "wpctf-local-session")

CONFIG = load_config()
KEY_STORE = KeyStore(CONFIG.database_path)
KEYS = KEY_STORE.load_or_create()
BLOCKCHAIN = BlockchainStore(CONFIG.database_path, KEYS.verification_key)

BOOTSTRAP_MARKER = "initial-last-year-link"


def _bootstrap_ready() -> bool:
    return KeyStore(CONFIG.database_path).bootstrap_marked(BOOTSTRAP_MARKER)


@app.before_request
def require_bootstrap():
    if request.path in {"/internal/health", "/internal/append"}:
        return None
    if not _bootstrap_ready():
        return jsonify(error="service is still starting"), 503
    return None


@app.get("/")
def winners() -> str:
    entries = _page_entries()
    inserted = set()
    for entry in BLOCKCHAIN.iter_links():
        link = parse_winner_payload(entry.block.payload)
        if link is not None:
            inserted.add((link.year, link.winner))
    winner_rows = [
        {
            "year": team.year,
            "name": team.name,
            "inserted": (team.year, team.name) in inserted,
        }
        for team in CONFIG.last_year_teams
    ]
    return render_template(
        "main.html.jinja",
        title="Sharing is caring",
        page_title="Sharing is caring",
        introduction="Inspect the live chain and add a valid signed link.",
        winners=winner_rows,
        chain_entries=entries,
        verification_key=encode_point(KEYS.verification_key).hex(),
        current_tip=entries[-1] if entries else None,
        flag=CONFIG.flag if _has_2026_link() else None,
    )


@app.get("/health")
def health() -> tuple[dict[str, str], int]:
    return {"status": "ok", "service": "blockchain"}, 200


@app.get("/internal/health")
def internal_health() -> tuple[dict[str, str], int]:
    return {"status": "ok", "service": "blockchain"}, 200


def _block_json(block: Block) -> dict[str, str]:
    return {"previous_hash": block.previous_hash.hex(), "payload": block.payload}


def _signature_json(signature: Signature | None) -> dict[str, str] | None:
    if signature is None:
        return None
    return {
        "c": encode_scalar(signature.c).hex(),
        "z": encode_scalar(signature.z).hex(),
    }


def _entry_json(entry) -> dict:
    return {
        "index": entry.index,
        "block": _block_json(entry.block),
        "block_hash": entry.block_hash.hex(),
        "signature": _signature_json(entry.signature),
    }


def _chain_json() -> list[dict]:
    return [_entry_json(entry) for entry in BLOCKCHAIN.chain()]


def _page_entries() -> list[dict]:
    """Return copyable, presentation-ready values for the live chain page."""

    chain = BLOCKCHAIN.chain()
    entries = []
    for entry in chain:
        entries.append(
            {
                "index": entry.index,
                "block": _block_json(entry.block),
                "block_hash": entry.block_hash.hex(),
                "signature": _signature_json(entry.signature),
                "is_genesis": entry.is_genesis,
                "valid": entry.is_genesis
                or (
                    entry.signature is not None
                    and entry.block.previous_hash == chain[entry.index - 1].block_hash
                    and verify_signature(
                        KEYS.verification_key, entry.block, entry.signature
                    )
                ),
            }
        )
    return entries


def _has_2026_link() -> bool:
    return any(
        (link := parse_winner_payload(entry.block.payload)) is not None
        and link.year == 2026
        for entry in BLOCKCHAIN.iter_links()
    )


def _public_state() -> dict:
    state = {
        "chain": _chain_json(),
        "verification_key": encode_point(KEYS.verification_key).hex(),
        "flag_unlocked": _has_2026_link(),
    }
    if state["flag_unlocked"]:
        state["flag"] = CONFIG.flag
    return state


@app.get("/api/state")
@app.get("/api/chain")
def public_state():
    """Return the chain and public verification material, never private keys."""
    return jsonify(_public_state()), 200



@app.post("/api/append")
@app.post("/api/links")
def public_append():
    """Validate and append one participant-submitted signed link."""
    try:
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise TypeError("request body must be an object")
        entry = BLOCKCHAIN.append(
            _parse_block(body.get("block")),
            _parse_signature(body.get("signature")),
        )
        response = _public_state()
        response["accepted"] = True
        response["entry"] = _entry_json(entry)
        return jsonify(response), 200
    except (BlockchainError, TypeError, ValueError) as exc:
        return jsonify(error=str(exc), accepted=False), 400


def _parse_block(value):
    if not isinstance(value, dict) or not isinstance(value.get("previous_hash"), str):
        raise TypeError("block must contain a previous_hash")
    previous_hash = bytes.fromhex(value["previous_hash"])
    if len(previous_hash) != 32 or previous_hash.hex() != value["previous_hash"]:
        raise ValueError("previous_hash must be canonical 32-byte hex")
    return Block(previous_hash, value.get("payload"))


def _parse_signature(value):
    if not isinstance(value, dict):
        raise TypeError("signature must be an object")
    c = value.get("c")
    z = value.get("z")
    if not isinstance(c, str) or not isinstance(z, str):
        raise TypeError("signature must contain c and z")
    return Signature(parse_scalar(bytes.fromhex(c)), parse_scalar(bytes.fromhex(z)))


@app.post("/internal/append")
def internal_append():
    """Private loopback endpoint used by bootstrap."""
    try:
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise TypeError("request body must be an object")
        entry = BLOCKCHAIN.append(
            _parse_block(body.get("block")),
            _parse_signature(body.get("signature")),
        )
        return jsonify(
            {"index": entry.index, "block_hash": entry.block_hash.hex()}
        ), 200
    except (BlockchainError, TypeError, ValueError) as exc:
        return jsonify(error=str(exc)), 400


if __name__ == "__main__":
    app.run(host="::", port=5000)
