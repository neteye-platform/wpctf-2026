"""Settlement file parser.

Record layout::

    H|ORIGINATOR|CURRENCY|DATE
    L|DEBIT|CREDIT|AMT|CUR|MEMO     (MEMO is the LAST field: only ``|``
                                     delimits; MEMO may contain spaces,
                                     quotes, parens, hyphens — never ``|``)
    T|RECORDS|TOTAL

The parser keeps the RAW line text for every record: trailer control totals
are verified over the RAW lines, before anything is prepared.

Any structural problem raises ParseError, which the pipeline turns into a
whole-file refusal.
"""
#R# an unparsable AMT is a parse error too, NOT a per-line failure, so it can never become a second shifter.
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Optional

MAX_MEMO_CHARS = 256

# Strict unsigned decimal with up to 4 fraction digits to fit
# ledger.movements.amount numeric(20,4). Deliberately stricter than Decimal()
# itself (which would happily eat 'nan', 'Infinity', underscores, signs).
AMT_RE = re.compile(r"^[0-9]{1,16}(\.[0-9]{1,4})?$")


class ParseError(ValueError):
    """Structural file problem -> whole-file refusal."""


@dataclass(frozen=True)
class SettlementLine:
    line_no: int          # 1-based number among L records (verdict key)
    debit: str
    credit: str
    amount_raw: str       # RAW AMT text exactly as submitted
    amount: Decimal       # parsed value of amount_raw
    currency: str
    memo: str             # everything after the 5th '|' — kept verbatim
    raw: str              # the whole RAW 'L|...' line


@dataclass(frozen=True)
class ParsedSettlement:
    originator: str
    currency: str
    file_date: Optional[str]
    lines: tuple[SettlementLine, ...]
    records_raw: str      # RAW trailer RECORDS text
    total_raw: str        # RAW trailer TOTAL text


def parse_amount(raw: str, what: str) -> Decimal:
    if not AMT_RE.match(raw):
        raise ParseError(f"{what} is not a valid amount: {raw!r}")
    try:
        return Decimal(raw)
    except InvalidOperation as exc:  # pragma: no cover - regex already gates
        raise ParseError(f"{what} is not a valid amount: {raw!r}") from exc


def memo_problem(memo: str) -> Optional[str]:
    """MEMO admission: None when the MEMO is admissible, else a short reason."""
    #R# ADR-0006 rule: <=256 printable Unicode chars, no NUL / control
    #R# characters, no <, no >. Apostrophes, quotes, parens, hyphens, SQL
    #R# keywords stay VALID. Line-based parsing already excludes newlines;
    #R# category[0] == 'C' covers NUL, Cc control chars and Cf format
    #R# characters.
    if len(memo) > MAX_MEMO_CHARS:
        return f"MEMO exceeds {MAX_MEMO_CHARS} characters"
    for ch in memo:
        if ch in ("<", ">"):
            return "MEMO contains a prohibited character"
        if unicodedata.category(ch)[0] == "C":
            return "MEMO contains a control character"
    return None


def parse_settlement_file(content: bytes) -> ParsedSettlement:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ParseError(f"file is not valid UTF-8: {exc}") from exc

    raw_lines = [
        line[:-1] if line.endswith("\r") else line
        for line in text.split("\n")
    ]
    # Ignore a single trailing blank line produced by the final newline and
    # any fully-empty blank lines; records must otherwise be contiguous.
    while raw_lines and raw_lines[-1] == "":
        raw_lines.pop()
    if not raw_lines:
        raise ParseError("empty file")

    header = raw_lines[0].split("|")
    if header[0] != "H" or len(header) < 3:
        raise ParseError("missing or malformed H| header record")
    originator = header[1].strip()
    currency = header[2].strip()
    file_date = header[3].strip() if len(header) > 3 and header[3].strip() else None
    if not originator or not currency:
        raise ParseError("header ORIGINATOR and CURRENCY are required")

    trailer = raw_lines[-1].split("|")
    if trailer[0] != "T" or len(trailer) != 3:
        raise ParseError("missing or malformed T| trailer record")
    records_raw, total_raw = trailer[1].strip(), trailer[2].strip()

    lines: list[SettlementLine] = []
    for raw in raw_lines[1:-1]:
        if raw == "":
            raise ParseError("blank record inside file")
        fields = raw.split("|", 5)  # MEMO is last: only '|' before it delimits
        if fields[0] != "L" or len(fields) != 6:
            raise ParseError(f"malformed L| record: {raw[:60]!r}")
        debit = fields[1].strip()
        credit = fields[2].strip()
        amount_raw = fields[3].strip()
        line_currency = fields[4].strip()
        memo = fields[5]  # verbatim: no stripping inside player text
        if not debit or not credit or not line_currency:
            raise ParseError(f"L| record missing account or currency: {raw[:60]!r}")
        amount = parse_amount(amount_raw, "line AMT")
        lines.append(
            SettlementLine(
                line_no=len(lines) + 1,
                debit=debit,
                credit=credit,
                amount_raw=amount_raw,
                amount=amount,
                currency=line_currency,
                memo=memo,
                raw=raw,
            )
        )

    if not lines:
        raise ParseError("settlement file contains no L| line records")

    # The trailer's own fields must at least be well-formed here; whether
    # they MATCH the raw lines is the control-total check in phase 1.
    if not records_raw.isdigit():
        raise ParseError(f"trailer RECORDS is not an integer: {records_raw!r}")
    parse_amount(total_raw, "trailer TOTAL")

    for line in lines:
        problem = memo_problem(line.memo)
        if problem:
            raise ParseError(f"line {line.line_no}: {problem}")

    return ParsedSettlement(
        originator=originator,
        currency=currency,
        file_date=file_date,
        lines=tuple(lines),
        records_raw=records_raw,
        total_raw=total_raw,
    )
