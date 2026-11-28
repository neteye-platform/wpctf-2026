"""SQLite-backed blockchain storage and signed-link validation."""

from __future__ import annotations

import secrets
import sqlite3
from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from share.secp256k1 import Point, encode_scalar, parse_scalar
from share.serialization import Block, Signature, block_hash
from share.signing import verify_signature


class BlockchainError(Exception):
    """Base class for blockchain storage and validation failures."""


class InvalidLink(BlockchainError):
    """The proposed link is not valid for the current chain."""


class TipChanged(InvalidLink):
    """The link was based on a tip that another writer already extended."""


@dataclass(frozen=True, slots=True)
class ChainEntry:
    """One canonical chain entry, including its computed block hash."""

    index: int
    block: Block
    block_hash: bytes
    signature: Signature | None

    @property
    def is_genesis(self) -> bool:
        return self.index == 0


class BlockchainStore:
    """Persist a trusted genesis and atomically append verified links."""

    GENESIS_PAYLOAD = "Playing CTF is fun!"

    def __init__(self, database: str | Path, verification_key: Point):
        self.database = str(database)
        self.verification_key = verification_key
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
                CREATE TABLE IF NOT EXISTS blockchain_entries (
                    entry_index INTEGER PRIMARY KEY,
                    previous_hash BLOB NOT NULL CHECK(length(previous_hash) = 32),
                    payload TEXT NOT NULL,
                    signature_c BLOB,
                    signature_z BLOB,
                    block_hash BLOB NOT NULL UNIQUE CHECK(length(block_hash) = 32),
                    CHECK (
                        (entry_index = 0 AND signature_c IS NULL AND signature_z IS NULL)
                        OR
                        (entry_index > 0 AND signature_c IS NOT NULL AND signature_z IS NOT NULL
                         AND length(signature_c) = 32 AND length(signature_z) = 32)
                    )
                )
                """
            )
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT entry_index FROM blockchain_entries ORDER BY entry_index LIMIT 1"
            ).fetchone()
            if row is None:
                genesis = Block(secrets.token_bytes(32), self.GENESIS_PAYLOAD)
                connection.execute(
                    """
                    INSERT INTO blockchain_entries
                    (entry_index, previous_hash, payload, signature_c, signature_z, block_hash)
                    VALUES (0, ?, ?, NULL, NULL, ?)
                    """,
                    (genesis.previous_hash, genesis.payload, block_hash(genesis)),
                )
            elif int(row["entry_index"]) != 0:
                connection.rollback()
                raise BlockchainError("blockchain is missing its genesis entry")
            connection.commit()

    @staticmethod
    def _entry_from_row(row: sqlite3.Row) -> ChainEntry:
        block = Block(bytes(row["previous_hash"]), str(row["payload"]))
        computed_hash = block_hash(block)
        stored_hash = bytes(row["block_hash"])
        if computed_hash != stored_hash:
            raise BlockchainError("stored block hash does not match its block")
        raw_c = row["signature_c"]
        raw_z = row["signature_z"]
        signature = None
        if raw_c is not None or raw_z is not None:
            if raw_c is None or raw_z is None:
                raise BlockchainError("stored signature is incomplete")
            signature = Signature(
                parse_scalar(bytes(raw_c)),
                parse_scalar(bytes(raw_z)),
            )
        return ChainEntry(int(row["entry_index"]), block, stored_hash, signature)

    def _read_entries(self, connection: sqlite3.Connection) -> list[ChainEntry]:
        rows = connection.execute(
            "SELECT * FROM blockchain_entries ORDER BY entry_index"
        ).fetchall()
        entries = [self._entry_from_row(row) for row in rows]
        if not entries or not entries[0].is_genesis or entries[0].signature is not None:
            raise BlockchainError("blockchain has no valid genesis entry")
        for previous, current in pairwise(entries):
            if current.index != previous.index + 1:
                raise BlockchainError("blockchain entry indexes are not contiguous")
            if current.block.previous_hash != previous.block_hash:
                raise BlockchainError("blockchain contains a broken parent link")
        return entries

    def chain(self) -> tuple[ChainEntry, ...]:
        with self._connection() as connection:
            return tuple(self._read_entries(connection))

    def tip(self) -> ChainEntry:
        entries = self.chain()
        return entries[-1]

    def append(self, block: Block, signature: Signature) -> ChainEntry:
        """Verify and append one link, atomically checking the current tip."""

        if not isinstance(block, Block):
            raise TypeError("block must be a Block")
        if not isinstance(signature, Signature):
            raise TypeError("signature must be a Signature")
        if not verify_signature(self.verification_key, block, signature):
            raise InvalidLink("signature does not verify for the block")

        candidate_hash = block_hash(block)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            entries = self._read_entries(connection)
            tip = entries[-1]
            if block.previous_hash != tip.block_hash:
                connection.rollback()
                raise TipChanged("block does not extend the current tip")
            index = tip.index + 1
            try:
                connection.execute(
                    """
                    INSERT INTO blockchain_entries
                    (entry_index, previous_hash, payload, signature_c, signature_z, block_hash)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        index,
                        block.previous_hash,
                        block.payload,
                        encode_scalar(signature.c),
                        encode_scalar(signature.z),
                        candidate_hash,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                connection.rollback()
                raise InvalidLink("block could not be appended") from exc
            connection.commit()
        return ChainEntry(index, block, candidate_hash, signature)

    def iter_links(self) -> Iterable[ChainEntry]:
        """Yield only signed links, excluding the trusted genesis entry."""

        yield from self.chain()[1:]
