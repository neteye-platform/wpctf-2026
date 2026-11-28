from __future__ import annotations

ALPHABETS = {
    "letters": "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "alnum": "abcdefghijklmnopqrstuvwxyz0123456789",
}

CASE_SENSITIVE = {
    "letters": True,
    "alnum": True,
}


def _shift_table(alphabet: str) -> dict[str, int]:
    return {ch: i for i, ch in enumerate(alphabet)}


def _normalize(ch: str, alphabet: str) -> str:
    """Fold a character to the case the alphabet itself uses for lookup.

    `letters` is uppercase, so this uppercases for lookup; `alnum` is
    lowercase, so this lowercases. In both cases `_vigenere` restores
    the input's original case on output (an `alnum` letter that shifts
    into the digit range loses its case -- digits have none).
    """
    return ch.lower() if alphabet.islower() else ch.upper()


def key_shifts(key: str, alphabet: str = "letters") -> list[int]:
    """Map a key string to its sequence of alphabet-position shifts."""
    alphabet_str = ALPHABETS[alphabet]
    table = _shift_table(alphabet_str)
    shifts = [
        table[norm]
        for norm in (_normalize(ch, alphabet_str) for ch in key)
        if norm in table
    ]
    if not shifts:
        raise ValueError("key must contain at least one alphabet character")
    return shifts


def minimal_period_shifts(shifts: list[int], max_period: int | None = None) -> list[int]:
    """Reduce a shift sequence to its shortest repeating unit.

    Two keys that repeat the same keystream (e.g. "WP" and "WPWP") are
    cryptographically equivalent even though their strings differ, so
    callers that need to compare keys for equivalence should compare the
    output of this function rather than the raw shift lists.
    """
    limit = min(max_period or len(shifts), len(shifts))
    for period in range(1, limit + 1):
        if all(shifts[i] == shifts[i % period] for i in range(len(shifts))):
            return shifts[:period]
    return shifts


def _vigenere(text: str, key: str, alphabet_name: str, sign: int) -> str:
    alphabet = ALPHABETS[alphabet_name]
    preserve_case = CASE_SENSITIVE[alphabet_name]
    table = _shift_table(alphabet)
    n = len(alphabet)
    shifts = key_shifts(key, alphabet_name)

    out = []
    key_pos = 0
    for ch in text:
        norm = _normalize(ch, alphabet)
        if norm not in table:
            out.append(ch)
            continue
        shift = sign * shifts[key_pos % len(shifts)]
        new_index = (table[norm] + shift) % n
        new_char = alphabet[new_index]
        if preserve_case:
            new_char = new_char.upper() if ch.isupper() else new_char.lower()
        out.append(new_char)
        key_pos += 1
    return "".join(out)


def vigenere_encrypt(text: str, key: str, alphabet: str = "letters") -> str:
    return _vigenere(text, key, alphabet, sign=+1)


def vigenere_decrypt(text: str, key: str, alphabet: str = "letters") -> str:
    return _vigenere(text, key, alphabet, sign=-1)


def recover_key(
    known_plaintext: str,
    ciphertext: str,
    alphabet: str = "letters",
    max_period: int = 32,
) -> str:
    alphabet_str = ALPHABETS[alphabet]
    table = _shift_table(alphabet_str)
    n = len(alphabet_str)

    shifts: list[int] = []
    for pch, cch in zip(known_plaintext, ciphertext):
        p_norm, c_norm = _normalize(pch, alphabet_str), _normalize(cch, alphabet_str)
        if p_norm not in table:
            continue
        if c_norm not in table:
            raise ValueError("plaintext/ciphertext alphabet-position mismatch")
        shifts.append((table[c_norm] - table[p_norm]) % n)

    if not shifts:
        raise ValueError("no alphabet characters in known_plaintext")

    period_shifts = minimal_period_shifts(shifts, max_period)
    return "".join(alphabet_str[s] for s in period_shifts)


CIPHERS = {
    "vigenere": (vigenere_encrypt, vigenere_decrypt),
}


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["enc", "dec"])
    parser.add_argument("text")
    parser.add_argument("key")
    parser.add_argument("--alphabet", default="letters", choices=list(ALPHABETS))
    args = parser.parse_args()

    fn = vigenere_encrypt if args.mode == "enc" else vigenere_decrypt
    print(fn(args.text, args.key, args.alphabet))
