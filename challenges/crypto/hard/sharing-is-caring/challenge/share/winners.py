"""Canonical application payloads for yearly winner links."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class WinnerLink:
    """The application data carried by one signed blockchain link."""

    year: int
    winner: str

    def __post_init__(self) -> None:
        if not isinstance(self.year, int) or isinstance(self.year, bool):
            raise TypeError("winner year must be an integer")
        if self.year < 1 or self.year > 9999:
            raise ValueError("winner year must be between 1 and 9999")
        if not isinstance(self.winner, str):
            raise TypeError("winner name must be a string")


def winner_payload(link: WinnerLink) -> str:
    """Serialize a winner link deterministically as a UTF-8 JSON string."""

    return json.dumps(
        {"winner": link.winner, "year": link.year},
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def parse_winner_payload(payload: str) -> WinnerLink | None:
    """Parse a canonical winner payload, rejecting alternate encodings."""

    if not isinstance(payload, str):
        return None
    try:
        value: Any = json.loads(payload)
    except (TypeError, ValueError):
        return None
    if not isinstance(value, dict) or set(value) != {"winner", "year"}:
        return None
    try:
        link = WinnerLink(value["year"], value["winner"])
    except (TypeError, ValueError):
        return None
    return link if winner_payload(link) == payload else None
