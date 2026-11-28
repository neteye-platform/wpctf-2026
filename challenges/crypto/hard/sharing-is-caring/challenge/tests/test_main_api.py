import tempfile
import unittest
from pathlib import Path

try:
    import flask  # noqa: F401
except ModuleNotFoundError:
    FLASK_AVAILABLE = False
else:
    FLASK_AVAILABLE = True

if FLASK_AVAILABLE:
    import main as blockchain_main
    from config import ChallengeConfig
    from server import BlockchainStore, KeyStore
    from share import (
        Block,
        WinnerLink,
        add_points,
        combine_responses,
        nonce_commitment,
        partial_response,
        signing_challenge,
        winner_payload,
    )


@unittest.skipUnless(FLASK_AVAILABLE, "Flask is installed in the container image")
class ParticipantApiTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        database = str(Path(self.tempdir.name) / "state.sqlite3")
        keys = KeyStore(database).load_or_create()
        self.keys = keys
        store = BlockchainStore(database, keys.verification_key)
        tip = store.tip()
        block = Block(
            tip.block_hash, winner_payload(WinnerLink(2025, "Tower of Hanoi"))
        )
        nonce_a, nonce_b = 7, 11
        combined_nonce = add_points(
            nonce_commitment(nonce_a), nonce_commitment(nonce_b)
        )
        challenge = signing_challenge(keys.verification_key, combined_nonce, block)
        signature = combine_responses(
            challenge,
            partial_response(keys.secret_a, nonce_a, challenge),
            partial_response(keys.secret_b, nonce_b, challenge),
        )
        store.append(block, signature)

        blockchain_main.CONFIG = ChallengeConfig(
            flag="WPCTF{api-test}", database_path=database
        )
        blockchain_main.KEYS = keys
        blockchain_main.BLOCKCHAIN = store

        self.client = blockchain_main.app.test_client()
        self.tip = block

    def tearDown(self):
        self.tempdir.cleanup()

    def test_state_contains_chain_and_public_key_but_no_private_key(self):
        response = self.client.get("/api/state")
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual(len(body["chain"]), 2)
        self.assertIn("verification_key", body)
        self.assertNotIn("x_a", body)
        self.assertNotIn("x_b", body)
        self.assertNotIn("flag", body)
        self.assertFalse(body["flag_unlocked"])

    def test_signing_is_not_implemented_by_the_ui_service(self):
        response = self.client.post("/api/sign/start", json={})
        self.assertEqual(response.status_code, 404)

    def test_invalid_public_append_does_not_mutate_chain(self):
        response = self.client.post(
            "/api/append",
            json={
                "block": {"previous_hash": "00" * 32, "payload": "bad"},
                "signature": {"c": "00" * 32, "z": "00" * 32},
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.get_json()["accepted"])
        self.assertEqual(len(blockchain_main.BLOCKCHAIN.chain()), 2)

    def test_home_page_shows_live_chain_and_keeps_flag_locked(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn("Entry 0", page)
        self.assertIn("Entry 1", page)
        self.assertIn(self.tip.payload, page)
        self.assertIn("Combined verification key", page)
        self.assertIn("Add a valid signed 2026 winner link", page)
        self.assertNotIn("WPCTF{api-test}", page)

    def test_home_page_shows_flag_after_valid_2026_link(self):
        store = blockchain_main.BLOCKCHAIN
        block = Block(
            store.tip().block_hash, winner_payload(WinnerLink(2026, "<chosen-team>"))
        )
        nonce_a, nonce_b = 17, 19
        combined_nonce = add_points(
            nonce_commitment(nonce_a), nonce_commitment(nonce_b)
        )
        challenge = signing_challenge(self.keys.verification_key, combined_nonce, block)
        signature = combine_responses(
            challenge,
            partial_response(self.keys.secret_a, nonce_a, challenge),
            partial_response(self.keys.secret_b, nonce_b, challenge),
        )
        store.append(block, signature)

        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn("WPCTF{api-test}", page)
        self.assertIn("&lt;chosen-team&gt;", page)
        self.assertIn("2026 link accepted", page)


if __name__ == "__main__":
    unittest.main()
