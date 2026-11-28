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
    WinnerLink,
    combine_responses,
    encode_point,
    nonce_commitment,
    partial_response,
    verify_signature,
    winner_payload,
)

if FLASK_AVAILABLE:
    from signing_service import SigningService, create_app
else:
    SigningService = create_app = None


@unittest.skipUnless(FLASK_AVAILABLE, "Flask is installed in the container image")
class SigningATests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.database = str(Path(self.tempdir.name) / "state.sqlite3")
        self.service = SigningService(self.database, "a")
        self.client = create_app(self.service).test_client()
        self.block = Block(
            bytes.fromhex("11" * 32), winner_payload(WinnerLink(2025, "Tower of Hanoi"))
        )

    def tearDown(self):
        self.tempdir.cleanup()

    def test_start_accepts_only_prior_winners(self):
        accepted = self.client.post("/sign/start", json={"block": _block_json(self.block)})
        self.assertEqual(accepted.status_code, 200)
        self.assertIn("session_id", accepted.get_json())

        rejected = self.client.post(
            "/sign/start",
            json={"block": _block_json(Block(self.block.previous_hash, "not a winner"))},
        )
        self.assertEqual(rejected.status_code, 403)

    def test_completion_returns_a_valid_partial_signature(self):
        start = self.client.post("/sign/start", json={"block": _block_json(self.block)})
        nonce_b = 23
        complete = self.client.post(
            "/sign/complete",
            json={
                "session_id": start.get_json()["session_id"],
                "block": _block_json(self.block),
                "nonce_commitment": encode_point(nonce_commitment(nonce_b)).hex(),
            },
        )
        self.assertEqual(complete.status_code, 200)
        result = complete.get_json()
        keys = KeyStore(self.database).load_or_create()
        signature = combine_responses(
            int(result["challenge"], 16),
            int(result["response"], 16),
            partial_response(keys.secret_b, nonce_b, int(result["challenge"], 16)),
        )
        self.assertTrue(verify_signature(keys.verification_key, self.block, signature))


def _block_json(block):
    return {"previous_hash": block.previous_hash.hex(), "payload": block.payload}


if __name__ == "__main__":
    unittest.main()
