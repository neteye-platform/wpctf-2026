"""Configuration shared by the challenge processes."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

DATABASE_PATH = "/data/sharing-is-caring.sqlite3"

SERVICE_PORTS = MappingProxyType(
    {
        "ui": 5000,
        "signing_a": 5001,
        "signing_b": 5002,
        "nginx": 8080,
    }
)


# This is intentionally public: the challenge statement hands x_B to the
# participant. It is a valid nonzero scalar below the secp256k1 group order.
VALIDATOR_B_PRIVATE_KEY = int(
    "3a4f8c2d1e9076b5a4938271605f4e3d2c1b0a9988776655443322110fedcba9", 16
)


@dataclass(frozen=True, slots=True)
class LastYearTeam:
    """A trusted previous-year winner."""

    year: int
    name: str


# The name is deliberately the value used by the challenge statement.  The
# id travels with the record so later block validation cannot accidentally
# compare a new block against a name from a different team.
LAST_YEAR_TEAMS = (
    LastYearTeam(year=2023, name="PEARACK"),
    LastYearTeam(year=2024, name="LoHacker"),
    LastYearTeam(year=2025, name="Tower of Hanoi"),
)


@dataclass(frozen=True, slots=True)
class ChallengeConfig:
    flag: str
    database_path: str = DATABASE_PATH

    @property
    def last_year_teams(self) -> tuple[LastYearTeam, ...]:
        return LAST_YEAR_TEAMS


def _required(environ: Mapping[str, str], name: str) -> str:
    value = environ.get(name)
    if value is None or value == "":
        raise RuntimeError(f"{name} environment variable is required")
    return value


def load_config(environ: Mapping[str, str] | None = None) -> ChallengeConfig:
    """Load the only runtime input supplied by the CTF platform."""

    values = os.environ if environ is None else environ
    return ChallengeConfig(flag=_required(values, "FLAG"))
