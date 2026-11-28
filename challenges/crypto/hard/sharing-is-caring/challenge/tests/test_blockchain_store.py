import tempfile
import threading
import unittest
from pathlib import Path

from server import BlockchainStore, InvalidLink, KeyStore, TipChanged
from share import (
    GENERATOR_ORDER,
    Block,
    Signature,
    add_points,
    combine_responses,
    nonce_commitment,
    partial_response,
    signing_challenge,
)


class BlockchainStoreTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.database = str(Path(self.tempdir.name) / "state.sqlite3")
        self.keys = KeyStore(self.database).load_or_create()
        self.store = BlockchainStore(self.database, self.keys.verification_key)

    def tearDown(self):
        self.tempdir.cleanup()

    def _signed(self, block: Block, nonce_a: int = 17, nonce_b: int = 23) -> Signature:
        combined_nonce = add_points(
            nonce_commitment(nonce_a), nonce_commitment(nonce_b)
        )
        challenge = signing_challenge(self.keys.verification_key, combined_nonce, block)
        return combine_responses(
            challenge,
            partial_response(self.keys.secret_a, nonce_a, challenge),
            partial_response(self.keys.secret_b, nonce_b, challenge),
        )

    def test_genesis_is_valid_and_stable_after_restart(self):
        first = self.store.chain()
        self.assertEqual(len(first), 1)
        self.assertTrue(first[0].is_genesis)
        self.assertIsNone(first[0].signature)
        restarted = BlockchainStore(self.database, self.keys.verification_key)
        self.assertEqual(restarted.chain(), first)

    def test_valid_link_is_accepted_and_chain_is_consistent(self):
        parent = self.store.tip()
        block = Block(parent.block_hash, "WINNING_TEAM")
        entry = self.store.append(block, self._signed(block))
        self.assertEqual(entry.index, 1)
        chain = self.store.chain()
        self.assertEqual(len(chain), 2)
        self.assertEqual(chain[1], entry)
        self.assertEqual(chain[1].block.previous_hash, chain[0].block_hash)

    def test_bad_parent_tampered_payload_and_bad_signature_are_rejected(self):
        parent = self.store.tip()
        block = Block(parent.block_hash, "WINNING_TEAM")
        signature = self._signed(block)
        with self.assertRaises(InvalidLink):
            self.store.append(Block(bytes.fromhex("22" * 32), block.payload), signature)
        with self.assertRaises(InvalidLink):
            self.store.append(Block(parent.block_hash, "tampered"), signature)
        with self.assertRaises(InvalidLink):
            self.store.append(
                block, Signature(signature.c, (signature.z + 1) % GENERATOR_ORDER)
            )
        self.assertEqual(len(self.store.chain()), 1)

    def test_two_links_cannot_extend_one_tip(self):
        parent = self.store.tip()
        blocks = [
            Block(parent.block_hash, "first"),
            Block(parent.block_hash, "second"),
        ]
        results = []
        barrier = threading.Barrier(2)

        def append(block):
            barrier.wait()
            try:
                results.append(("ok", self.store.append(block, self._signed(block))))
            except (InvalidLink, TipChanged) as exc:
                results.append(("error", exc))

        threads = [threading.Thread(target=append, args=(block,)) for block in blocks]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sum(status == "ok" for status, _ in results), 1)
        self.assertEqual(len(self.store.chain()), 2)

    def test_arbitrary_payload_is_preserved_exactly(self):
        payload = " équipe / 007 | newline\nemoji 🚩 "
        block = Block(self.store.tip().block_hash, payload)
        entry = self.store.append(block, self._signed(block))
        self.assertEqual(entry.block.payload, payload)
        self.assertEqual(self.store.tip().block.payload, payload)

    def test_invalid_link_does_not_contain_or_reveal_a_flag(self):
        block = Block(self.store.tip().block_hash, "not-a-flag")
        with self.assertRaises(InvalidLink) as raised:
            self.store.append(block, Signature(0, 0))
        self.assertNotIn("flag", str(raised.exception).lower())


if __name__ == "__main__":
    unittest.main()
