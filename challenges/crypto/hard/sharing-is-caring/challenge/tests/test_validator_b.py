import tempfile
import unittest
from pathlib import Path

try:
    import flask  # noqa: F401
except ModuleNotFoundError:
    FLASK_AVAILABLE = False
else:
    FLASK_AVAILABLE = True

from server import KeyStore
from share import (
    Block,
    add_points,
    combine_responses,
    nonce_commitment,
    partial_response,
    signing_challenge,
    verify_signature,
)

if FLASK_AVAILABLE:
    from signing_service import SigningService, create_app
else:
    SigningService = create_app = None


@unittest.skipUnless(FLASK_AVAILABLE, "Flask is installed in the container image")
class SigningBTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.database = str(Path(self.tempdir.name) / "state.sqlite3")
        self.service = SigningService(self.database, "b")
        self.client = create_app(self.service).test_client()
        self.block = Block(bytes.fromhex("11" * 32), "WINNING_TEAM")

    def tearDown(self):
        self.tempdir.cleanup()

    def test_start_rejects_caller_supplied_nonce(self):
        response = self.client.post(
            "/sign/start",
            json={"block": _block_json(self.block), "nonce": "00" * 31 + "01"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("internal implementation detail", response.get_json()["error"])

    def test_completion_returns_b_partial_signature(self):
        start = self.client.post("/sign/start", json={"block": _block_json(self.block)})
        session = self.service.sessions.get(start.get_json()["session_id"])
        keys = KeyStore(self.database).load_or_create()
        nonce_a = 31
        challenge = signing_challenge(
            keys.verification_key,
            add_points(nonce_commitment(nonce_a), session.nonce_commitment),
            self.block,
        )
        complete = self.client.post(
            "/sign/complete",
            json={
                "session_id": session.session_id,
                "block": _block_json(self.block),
                "challenge": f"{challenge:064x}",
            },
        )
        self.assertEqual(complete.status_code, 200)
        signature = combine_responses(
            challenge,
            partial_response(keys.secret_a, nonce_a, challenge),
            int(complete.get_json()["response"], 16),
        )
        self.assertTrue(verify_signature(keys.verification_key, self.block, signature))


def _block_json(block):
    return {"previous_hash": block.previous_hash.hex(), "payload": block.payload}


if __name__ == "__main__":
    unittest.main()
