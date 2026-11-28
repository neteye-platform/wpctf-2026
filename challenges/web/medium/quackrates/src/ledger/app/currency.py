"""Currency admission policy."""
#R# Deliberately GENERIC.
#R#
#R# Per the frozen contract pin, intake/admission logic (pipeline phases 1 and 2)
#R# must hold NO reserve-awareness: no is_bank, no reserve concept, no 'XDR'
#R# literal. That knowledge lives solely in the phase-3 annotation routing
#R# (app.annotate). This module contains only the general settlement rule:
#R#
#R#   a line may credit only an account holding the line's own declared
#R#   destination currency.
#R#
#R# The reserve currency is unobtainable because it is on no offered list, which
#R# makes the general rule protect the interesting account *without* the rule
#R# mentioning it.
from __future__ import annotations

#: Currencies a customer account may be opened in (frozen contract § Seed).
#: The reserve currency is absent from this list by design — and this module
#: must not name or special-case it.
OFFERED_CURRENCIES: tuple[str, ...] = (
    "USD",
    "EUR",
    "GBP",
    "JPY",
    "CHF",
    "CAD",
    "AUD",
    "SEK",
)


def beneficiary_currency_admissible(
    credit_account_currency: str, line_currency: str
) -> bool:
    """Admission rule: the credited account must hold the line's currency.

    Directional by design: no currency constraint applies to the debit side,
    otherwise no movement could ever cross a currency boundary and conversion
    would be dead code.
    """
    return credit_account_currency == line_currency


def is_offered_currency(code: str) -> bool:
    return code in OFFERED_CURRENCIES
