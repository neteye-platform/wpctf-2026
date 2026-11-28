import tempfile
import unittest
from pathlib import Path

try:
    import flask  # noqa: F401
except ModuleNotFoundError:
    FLASK_AVAILABLE = False
else:
    FLASK_AVAILABLE = True

from bootstrap import bootstrap_once
from config import SERVICE_PORTS, ChallengeConfig
from server import BlockchainStore, KeyStore
from share import Block, Signature, parse_scalar, parse_winner_payload

if FLASK_AVAILABLE:
    from signing_service import SigningService
else:
    SigningService = None


class InProcessBootstrapClient:
    """Route bootstrap's loopback calls to the three service instances."""

    def __init__(self, database: str):
        self.signing_a = SigningService(database, "a")
        self.signing_b = SigningService(database, "b")
        keys = KeyStore(database).load_or_create()
        self.blockchain = BlockchainStore(database, keys.verification_key)

    def request(self, port, path, body=None):
        if path in {"/health", "/internal/health"}:
            return {"status": "ok"}
        if port == SERVICE_PORTS["signing_a"]:
            if path == "/sign/start":
                return self.signing_a.start(_block(body["block"]))
            if path == "/sign/complete":
                return self.signing_a.complete(
                    body["session_id"],
                    _block(body["block"]),
                    body["nonce_commitment"],
                )
        if port == SERVICE_PORTS["signing_b"]:
            if path == "/sign/start":
                return self.signing_b.start(_block(body["block"]))
            if path == "/sign/complete":
                return self.signing_b.complete(
                    body["session_id"], _block(body["block"]), body["challenge"]
                )
        if port == SERVICE_PORTS["ui"] and path == "/internal/append":
            entry = self.blockchain.append(
                _block(body["block"]),
                Signature(
                    parse_scalar(bytes.fromhex(body["signature"]["c"])),
                    parse_scalar(bytes.fromhex(body["signature"]["z"])),
                ),
            )
            return {"index": entry.index, "block_hash": entry.block_hash.hex()}
        raise AssertionError(f"unexpected bootstrap request: {port} {path}")


def _block(value):
    return Block(bytes.fromhex(value["previous_hash"]), value["payload"])


@unittest.skipUnless(FLASK_AVAILABLE, "Flask is installed in the container image")
class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.database = str(Path(self.tempdir.name) / "state.sqlite3")
        self.config = ChallengeConfig(flag="WPCTF{test}", database_path=self.database)
        self.client = InProcessBootstrapClient(self.database)

    def tearDown(self):
        self.tempdir.cleanup()

    def test_bootstraps_historical_links_and_is_idempotent(self):
        self.assertTrue(bootstrap_once(self.config, client=self.client))
        keys = KeyStore(self.database).load_or_create()
        store = BlockchainStore(self.database, keys.verification_key)
        chain = store.chain()
        self.assertEqual(len(chain), 3)
        self.assertEqual(parse_winner_payload(chain[1].block.payload).winner, "PEARACK")
        self.assertEqual(parse_winner_payload(chain[2].block.payload).winner, "LoHacker")
        self.assertFalse(bootstrap_once(self.config, client=self.client))

    def test_bootstrap_marker_is_written_only_after_append(self):
        class FailingClient(InProcessBootstrapClient):
            def request(self, port, path, body=None):
                if port == SERVICE_PORTS["ui"] and path == "/internal/append":
                    raise RuntimeError("append failed")
                return super().request(port, path, body)

        with self.assertRaises(RuntimeError):
            bootstrap_once(self.config, client=FailingClient(self.database))
        self.assertFalse(
            KeyStore(self.database).bootstrap_marked("initial-last-year-link")
        )


if __name__ == "__main__":
    unittest.main()
