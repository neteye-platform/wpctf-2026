import sqlite3
import tempfile
import unittest
from pathlib import Path

from server import SessionNotFound, SessionStore
from share import Block, block_hash, nonce_commitment


class SessionStoreTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.database = Path(self.tempdir.name) / "sessions.sqlite3"
        self.store = SessionStore(self.database)
        self.block_hash = block_hash(Block(b"b" * 32, "team"))

    def tearDown(self):
        self.tempdir.cleanup()

    def test_257_sessions_survive_separate_store_instances(self):
        sessions = []
        for index in range(257):
            request_store = SessionStore(self.database)
            sessions.append(
                request_store.create(
                    self.block_hash,
                    index + 1,
                    nonce_commitment(index + 1),
                    now=100,
                )
            )
        self.assertEqual(len({session.session_id for session in sessions}), 257)
        self.assertTrue(all(session.result_data is None for session in sessions))

        for index, session in enumerate(reversed(sessions)):
            result = SessionStore(self.database).finish(
                session.session_id,
                f"response-{index}".encode(),
            )
            self.assertEqual(result.result_data, f"response-{index}".encode())

        with sqlite3.connect(self.database) as connection:
            remaining = connection.execute(
                "SELECT COUNT(*) FROM signing_sessions"
            ).fetchone()[0]
        self.assertEqual(remaining, 0)

    def test_finish_consumes_the_session_row(self):
        session = self.store.create(self.block_hash, 1, nonce_commitment(1), now=100)
        result = self.store.finish(session.session_id, b"first")
        self.assertEqual(result.result_data, b"first")
        with self.assertRaises(SessionNotFound):
            self.store.get(session.session_id)
        with self.assertRaises(SessionNotFound):
            self.store.finish(session.session_id, b"replay")

    def test_session_ids_are_bound_to_their_own_data(self):
        first = self.store.create(self.block_hash, 1, nonce_commitment(1), now=100)
        second = self.store.create(self.block_hash, 2, nonce_commitment(2), now=100)
        result = self.store.finish(first.session_id, b"first")
        self.assertEqual(result.nonce_secret, 1)
        self.assertEqual(self.store.get(second.session_id).nonce_secret, 2)

    def test_open_sessions_have_no_expiration(self):
        session = self.store.create(self.block_hash, 1, nonce_commitment(1), now=100)
        self.assertIsNone(self.store.get(session.session_id).result_data)
        self.assertEqual(self.store.get(session.session_id).created_at, 100)

    def test_validation_rejects_noncanonical_inputs(self):
        with self.assertRaises(ValueError):
            self.store.create(b"short", 1, nonce_commitment(1), now=100)
        with self.assertRaises(ValueError):
            self.store.create(self.block_hash, 0, nonce_commitment(1), now=100)
        with self.assertRaises(TypeError):
            self.store.finish("missing", "not-bytes")


if __name__ == "__main__":
    unittest.main()
