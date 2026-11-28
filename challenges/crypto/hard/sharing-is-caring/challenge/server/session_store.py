"""Transactional SQLite-backed storage for logical signing sessions."""

from __future__ import annotations

import secrets
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from share.secp256k1 import (
    Point,
    encode_point,
    encode_scalar,
    parse_point,
    parse_scalar,
)


class SessionStoreError(Exception):
    """Base class for session-store failures."""


class SessionNotFound(SessionStoreError):
    pass


@dataclass(frozen=True, slots=True)
class SigningSession:
    session_id: str
    block_hash: bytes
    nonce_secret: int
    nonce_commitment: Point
    created_at: float
    result_data: bytes | None


class SessionStore:
    """Store only open signing sessions in SQLite.

    A store operation opens and closes its own SQLite connection.  Callers may
    therefore use one store instance from separate HTTP requests or processes;
    the database, not a process-local dictionary, is authoritative. A session
    is deleted atomically when ``finish`` is called, and is never retained
    after that operation.
    """

    def __init__(self, database: str | Path, *, namespace: str = ""):
        if not isinstance(namespace, str):
            raise TypeError("namespace must be a string")
        self.database = str(database)
        self.namespace = namespace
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
                CREATE TABLE IF NOT EXISTS signing_sessions (
                    session_id TEXT PRIMARY KEY,
                    block_hash BLOB NOT NULL CHECK(length(block_hash) = 32),
                    nonce_secret BLOB NOT NULL CHECK(length(nonce_secret) = 32),
                    nonce_commitment BLOB NOT NULL CHECK(length(nonce_commitment) = 33),
                    created_at REAL NOT NULL
                )
                """
            )

    @staticmethod
    def _validate_block_hash(block_hash: bytes) -> None:
        if not isinstance(block_hash, bytes) or len(block_hash) != 32:
            raise ValueError("block_hash must be exactly 32 bytes")

    @staticmethod
    def _validate_result_data(result_data: bytes) -> None:
        if not isinstance(result_data, bytes):
            raise TypeError("result_data must be bytes")
        if len(result_data) > 1 << 20:
            raise ValueError("result_data is too large")

    @staticmethod
    def _row_to_session(row: sqlite3.Row) -> SigningSession:
        return SigningSession(
            session_id=row["session_id"],
            block_hash=bytes(row["block_hash"]),
            nonce_secret=parse_scalar(bytes(row["nonce_secret"])),
            nonce_commitment=parse_point(bytes(row["nonce_commitment"])),
            created_at=float(row["created_at"]),
            result_data=None,
        )

    def create(
        self,
        block_hash: bytes,
        nonce_secret: int,
        nonce_commitment: Point,
        *,
        now: float | None = None,
    ) -> SigningSession:
        """Create an open session with a fresh opaque identifier."""

        self._validate_block_hash(block_hash)
        if not isinstance(nonce_secret, int) or nonce_secret <= 0:
            raise ValueError("nonce_secret must be a positive scalar")
        secret_bytes = encode_scalar(nonce_secret)
        commitment_bytes = encode_point(nonce_commitment)
        timestamp = time.time() if now is None else float(now)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for _ in range(5):
                prefix = f"{self.namespace}:" if self.namespace else ""
                session_id = f"{prefix}{secrets.token_urlsafe(32)}"
                try:
                    connection.execute(
                        """
                        INSERT INTO signing_sessions
                        (session_id, block_hash, nonce_secret, nonce_commitment,
                         created_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            session_id,
                            block_hash,
                            secret_bytes,
                            commitment_bytes,
                            timestamp,
                        ),
                    )
                    connection.commit()
                    return self.get(session_id)
                except sqlite3.IntegrityError:
                    continue
            connection.rollback()
        raise SessionStoreError("could not allocate a unique session ID")

    def get(self, session_id: str) -> SigningSession:
        """Read an open session."""

        if (
            not isinstance(session_id, str)
            or not session_id
            or (self.namespace and not session_id.startswith(f"{self.namespace}:"))
        ):
            raise SessionNotFound("invalid session ID")
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM signing_sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
        if row is None:
            raise SessionNotFound("session does not exist")
        return self._row_to_session(row)

    def finish(
        self,
        session_id: str,
        result_data: bytes,
    ) -> SigningSession:
        """Atomically consume one open session.

        The caller supplies opaque result data; protocol layers can store
        a canonical B response or another serialized result without coupling
        this primitive to a particular validator API.
        """

        if (
            not isinstance(session_id, str)
            or not session_id
            or (self.namespace and not session_id.startswith(f"{self.namespace}:"))
        ):
            raise SessionNotFound("invalid session ID")
        self._validate_result_data(result_data)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM signing_sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            if row is None:
                connection.rollback()
                raise SessionNotFound("session does not exist")
            connection.execute(
                "DELETE FROM signing_sessions WHERE session_id = ?", (session_id,)
            )
            connection.commit()
        return SigningSession(
            session_id=row["session_id"],
            block_hash=bytes(row["block_hash"]),
            nonce_secret=parse_scalar(bytes(row["nonce_secret"])),
            nonce_commitment=parse_point(bytes(row["nonce_commitment"])),
            created_at=float(row["created_at"]),
            result_data=result_data,
        )
