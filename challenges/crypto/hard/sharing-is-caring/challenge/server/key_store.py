"""Persistent key material and challenge metadata backed by SQLite."""

from __future__ import annotations

import secrets
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from config import VALIDATOR_B_PRIVATE_KEY
from share.secp256k1 import (
    GENERATOR_ORDER,
    Point,
    combine_public_keys,
    derive_public_key,
    encode_point,
    encode_scalar,
    parse_point,
    parse_scalar,
)


@dataclass(frozen=True, slots=True)
class KeyMaterial:
    """The complete key set, available only to trusted bootstrap code."""

    secret_a: int
    secret_b: int
    public_a: Point
    public_b: Point
    verification_key: Point


@dataclass(frozen=True, slots=True)
class PublicKeyMaterial:
    """The public subset safe for validator and participant-facing code."""

    public_a: Point
    public_b: Point
    verification_key: Point


class KeyStore:
    """Create once and then persist the challenge key set in SQLite."""

    def __init__(self, database: str | Path):
        self.database = str(database)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database, timeout=10.0, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 10000")
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _connection(self):
        connection = self._connect()
        try:
            yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        database_path = Path(self.database)
        if self.database != ":memory:":
            database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS challenge_keys (
                    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
                    secret_a BLOB NOT NULL CHECK(length(secret_a) = 32),
                    secret_b BLOB NOT NULL CHECK(length(secret_b) = 32),
                    public_a BLOB NOT NULL CHECK(length(public_a) = 33),
                    public_b BLOB NOT NULL CHECK(length(public_b) = 33),
                    verification_key BLOB NOT NULL CHECK(length(verification_key) = 33)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS challenge_metadata (
                    name TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS bootstrap_markers (
                    name TEXT PRIMARY KEY,
                    marked_at REAL NOT NULL
                )
                """
            )

    @staticmethod
    def _new_secret() -> int:
        return secrets.randbelow(GENERATOR_ORDER - 1) + 1

    @staticmethod
    def _decode_key_row(row: sqlite3.Row) -> KeyMaterial:
        secret_a = parse_scalar(bytes(row["secret_a"]))
        secret_b = parse_scalar(bytes(row["secret_b"]))
        if secret_a == 0 or secret_b == 0:
            raise ValueError("stored private key must be nonzero")
        public_a = parse_point(bytes(row["public_a"]))
        public_b = parse_point(bytes(row["public_b"]))
        verification_key = parse_point(bytes(row["verification_key"]))
        expected_a = derive_public_key(secret_a)
        expected_b = derive_public_key(secret_b)
        expected_combined = combine_public_keys(expected_a, expected_b)
        if (public_a, public_b, verification_key) != (
            expected_a,
            expected_b,
            expected_combined,
        ):
            raise ValueError("stored public key material does not match private keys")
        return KeyMaterial(secret_a, secret_b, public_a, public_b, verification_key)

    def load_or_create(self) -> KeyMaterial:
        """Load the singleton key set or create it exactly once."""

        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM challenge_keys WHERE singleton = 1"
            ).fetchone()
            if row is None:
                secret_a = self._new_secret()
                secret_b = VALIDATOR_B_PRIVATE_KEY
                public_a = derive_public_key(secret_a)
                public_b = derive_public_key(secret_b)
                verification_key = combine_public_keys(public_a, public_b)
                connection.execute(
                    """
                    INSERT INTO challenge_keys
                    (singleton, secret_a, secret_b, public_a, public_b, verification_key)
                    VALUES (1, ?, ?, ?, ?, ?)
                    """,
                    (
                        encode_scalar(secret_a),
                        encode_scalar(secret_b),
                        encode_point(public_a),
                        encode_point(public_b),
                        encode_point(verification_key),
                    ),
                )
                connection.commit()
                return KeyMaterial(
                    secret_a,
                    secret_b,
                    public_a,
                    public_b,
                    verification_key,
                )
            connection.commit()
            return self._decode_key_row(row)

    def public_keys(self) -> PublicKeyMaterial:
        material = self.load_or_create()
        return PublicKeyMaterial(
            material.public_a,
            material.public_b,
            material.verification_key,
        )

    def metadata(self, name: str) -> str | None:
        if not isinstance(name, str) or not name:
            raise ValueError("metadata name must be a non-empty string")
        with self._connection() as connection:
            row = connection.execute(
                "SELECT value FROM challenge_metadata WHERE name = ?", (name,)
            ).fetchone()
        return None if row is None else str(row["value"])

    def set_metadata(self, name: str, value: str) -> None:
        if not isinstance(name, str) or not name:
            raise ValueError("metadata name must be a non-empty string")
        if not isinstance(value, str):
            raise TypeError("metadata value must be a string")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT INTO challenge_metadata(name, value) VALUES (?, ?) "
                "ON CONFLICT(name) DO UPDATE SET value = excluded.value",
                (name, value),
            )
            connection.commit()

    def mark_bootstrap(self, name: str, marked_at: float) -> None:
        if not isinstance(name, str) or not name:
            raise ValueError("bootstrap marker name must be non-empty")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT OR IGNORE INTO bootstrap_markers(name, marked_at) VALUES (?, ?)",
                (name, float(marked_at)),
            )
            connection.commit()

    def bootstrap_marked(self, name: str) -> bool:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT 1 FROM bootstrap_markers WHERE name = ?", (name,)
            ).fetchone()
        return row is not None
