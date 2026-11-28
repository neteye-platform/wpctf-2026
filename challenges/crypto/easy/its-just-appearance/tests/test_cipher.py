import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cipher import vigenere_encrypt, vigenere_decrypt, recover_key, CIPHERS

REFERENCE_PLAINTEXT = (
    "The flag for this challenge is WPCTF{steganography_is_not_cryptography}"
)
REFERENCE_KEY = "GLYPH"
REFERENCE_CIPHERTEXT = (
    "Zsc usgr ddy zsgh jnljaltrc xz CAAIM{yecvhtzeghvsw_xz_tzr_ryeardnxlnwf}"
)


def test_reference_vector_encrypt():
    assert vigenere_encrypt(REFERENCE_PLAINTEXT, REFERENCE_KEY) == REFERENCE_CIPHERTEXT


def test_reference_vector_decrypt():
    assert vigenere_decrypt(REFERENCE_CIPHERTEXT, REFERENCE_KEY) == REFERENCE_PLAINTEXT


@pytest.mark.parametrize(
    "text,key",
    [
        ("Hello, World!", "KEY"),
        ("WPCTF{some_flag_here}", "LONGERKEYTHANTEXT"),
        ("", "A"),
        ("No letters here: 123 456!", "ZZZ"),
    ],
)
def test_roundtrip_letters(text, key):
    ciphertext = vigenere_encrypt(text, key)
    assert vigenere_decrypt(ciphertext, key) == text


def test_case_is_preserved_for_letters_alphabet():
    ciphertext = vigenere_encrypt("Hello World", "KEY")
    assert ciphertext[0].isupper()
    assert ciphertext.split()[1][0:1].isupper()


def test_non_alphabet_characters_pass_through_unchanged():
    text = "a_b{c}d 1e2f3"
    ciphertext = vigenere_encrypt(text, "KEY")
    for ch, orig in zip(ciphertext, text):
        if not orig.isalpha():
            assert ch == orig


def test_non_alphabet_characters_do_not_advance_the_key():
    with_junk = vigenere_encrypt("a___b", "KEY")
    without_junk = vigenere_encrypt("ab", "KEY")
    assert with_junk[0] == without_junk[0]
    assert with_junk[-1] == without_junk[-1]


def test_all_a_key_is_identity():
    text = "The quick brown fox! 123"
    assert vigenere_encrypt(text, "AAAA") == text
    assert vigenere_decrypt(text, "AAAA") == text


def test_recover_key_from_crib():
    crib = "The flag for this challenge is"
    assert recover_key(crib, REFERENCE_CIPHERTEXT) == REFERENCE_KEY


def test_recover_key_short_crib_still_matches_known_prefix():
    short_crib = "The fla"
    recovered = recover_key(short_crib, REFERENCE_CIPHERTEXT)
    assert REFERENCE_KEY.startswith(recovered) or recovered.startswith(REFERENCE_KEY)


def test_vigenere_registered_in_ciphers():
    assert "vigenere" in CIPHERS
    encrypt, decrypt = CIPHERS["vigenere"]
    assert encrypt is vigenere_encrypt
    assert decrypt is vigenere_decrypt


def test_unknown_alphabet_raises():
    with pytest.raises(KeyError):
        vigenere_encrypt("abc", "KEY", alphabet="not-a-real-alphabet")


def test_empty_key_raises():
    with pytest.raises(ValueError):
        vigenere_encrypt("abc", "123", alphabet="letters")


def test_alnum_roundtrip():
    # Only lowercase letters round-trip exactly: an uppercase `alnum`
    # letter whose shift lands in the digit range comes back lowercase
    # (digits carry no case).
    text = "wpctf{l33t_5p34k}"
    ciphertext = vigenere_encrypt(text, "key", alphabet="alnum")
    assert vigenere_decrypt(ciphertext, "key", alphabet="alnum") == text


def test_alnum_preserves_case_of_letters_that_stay_letters():
    assert vigenere_encrypt("A", "b", alphabet="alnum") == "B"
    assert vigenere_encrypt("a", "b", alphabet="alnum") == "b"
    assert vigenere_encrypt("W", "b", alphabet="alnum") == "X"
    assert vigenere_decrypt("B", "b", alphabet="alnum") == "A"


def test_alnum_actually_shifts_digits():
    ciphertext = vigenere_encrypt("0123456789", "b", alphabet="alnum")
    assert ciphertext != "0123456789"


def test_alnum_letters_can_shift_into_digits():
    # 36-symbol alphabet (a-z0-9): a shift can cross from a letter into a
    # digit (case rides along only while the character stays a letter).
    assert vigenere_encrypt("z", "b", alphabet="alnum") == "0"


def test_alnum_recover_key_from_crib():
    crib = "the flag for this challenge is "
    plaintext = crib + "WPCTF{l33t_5p34k}"
    ciphertext = vigenere_encrypt(plaintext, "gglyph", alphabet="alnum")
    assert recover_key(crib, ciphertext, alphabet="alnum") == "gglyph"
