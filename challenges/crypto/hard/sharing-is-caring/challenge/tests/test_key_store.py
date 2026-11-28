import sqlite3
import tempfile
import unittest
from pathlib import Path

from server import KeyStore


class KeyStoreTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.database = Path(self.tempdir.name) / "challenge.sqlite3"

    def tearDown(self):
        self.tempdir.cleanup()

    def test_key_set_is_generated_once_and_survives_restart(self):
        first = KeyStore(self.database).load_or_create()
        second = KeyStore(self.database).load_or_create()
        self.assertEqual(first, second)
        self.assertEqual(
            KeyStore(self.database).public_keys().verification_key,
            first.verification_key,
        )

    def test_new_database_gets_a_different_key_set(self):
        first = KeyStore(self.database).load_or_create()
        other_database = Path(self.tempdir.name) / "other.sqlite3"
        second = KeyStore(other_database).load_or_create()
        self.assertNotEqual(first.secret_a, second.secret_a)
        self.assertEqual(first.secret_b, second.secret_b)

    def test_schema_initialization_is_idempotent(self):
        KeyStore(self.database).load_or_create()
        KeyStore(self.database).load_or_create()
        with sqlite3.connect(self.database) as connection:
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
        self.assertTrue(
            {"challenge_keys", "challenge_metadata", "bootstrap_markers"} <= tables
        )

    def test_metadata_and_bootstrap_markers_are_persistent_and_idempotent(self):
        store = KeyStore(self.database)
        self.assertIsNone(store.metadata("WINNING_TEAM"))
        store.set_metadata("WINNING_TEAM", "last-year")
        self.assertEqual(KeyStore(self.database).metadata("WINNING_TEAM"), "last-year")
        self.assertFalse(store.bootstrap_marked("initial-chain"))
        store.mark_bootstrap("initial-chain", 100)
        store.mark_bootstrap("initial-chain", 200)
        self.assertTrue(KeyStore(self.database).bootstrap_marked("initial-chain"))

    def test_public_accessor_does_not_expose_private_scalars(self):
        public = KeyStore(self.database).public_keys()
        self.assertFalse(hasattr(public, "secret_a"))
        self.assertFalse(hasattr(public, "secret_b"))


if __name__ == "__main__":
    unittest.main()
