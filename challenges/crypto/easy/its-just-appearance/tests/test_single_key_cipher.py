import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cipher import recover_key, vigenere_decrypt
from generate import build_ciphertext, load_config, load_flag

SENTENCE = "the flag for this challenge is "


def test_real_flag_contains_digits():
    assert any(ch.isdigit() for ch in load_flag())


def test_key_has_a_coincidental_short_period_prefix():
    # By design (see challenge.toml): the key's first 4 characters
    # coincidentally look like a period-3 key repeating (key[3] == key[0],
    # but key[1] != key[0] so it isn't *actually* period-1 or period-3),
    # and the real key is longer than that.
    config = load_config()
    key = config["cipher"]["key"]
    assert len(key) > 4
    assert key[3] == key[0]
    assert key[1] != key[0]


def test_ciphertext_recovers_the_real_flag_via_a_known_plaintext_attack():
    config = load_config()
    flag = load_flag()
    plaintext, ciphertext, sentence = build_ciphertext(config, flag)
    assert sentence == SENTENCE

    alphabet = config["cipher"]["alphabet"]
    key = recover_key(sentence, ciphertext, alphabet)
    recovered_plaintext = vigenere_decrypt(ciphertext, key, alphabet)

    assert recovered_plaintext == plaintext
    assert flag in recovered_plaintext


def test_short_crib_recovers_a_shorter_decoy_key():
    # A crib that only covers the key's coincidental period-3-looking
    # prefix (see test_key_has_a_coincidental_short_period_prefix) recovers
    # a shorter, wrong key -- the false period-3 key, a strict prefix of
    # the real one -- instead of the real one. "the f" spans exactly 4
    # alphabet characters (spaces are skipped and consume no keystream), so
    # the 4th shift actually confirms the bogus period-3 hypothesis rather
    # than leaving it untested.
    config = load_config()
    flag = load_flag()
    _, ciphertext, sentence = build_ciphertext(config, flag)
    alphabet = config["cipher"]["alphabet"]
    real_key = config["cipher"]["key"]

    short_crib = sentence[:5]
    decoy_key = recover_key(short_crib, ciphertext, alphabet)

    assert decoy_key == real_key[:3]  # the actual false period, not just some prefix
    assert decoy_key != real_key


def test_ciphertext_has_no_digits_before_the_word_challenge():
    # By design (see challenge.toml): the key's shift values are small
    # enough that no letter in "the flag for this challenge" ever wraps
    # into the digit range of the `alnum` alphabet.
    config = load_config()
    flag = load_flag()
    plaintext, ciphertext, sentence = build_ciphertext(config, flag)

    prefix_end = plaintext.index("challenge") + len("challenge")
    assert not any(ch.isdigit() for ch in ciphertext[:prefix_end])


def test_ciphertext_still_shows_the_flag_shape():
    config = load_config()
    flag = load_flag()
    plaintext, ciphertext, _ = build_ciphertext(config, flag)

    flag_start = plaintext.find(flag)
    ciphertext_flag_region = ciphertext[flag_start : flag_start + len(flag)]

    # `{`, `}` and `_` are never part of the `alnum` alphabet, so they pass
    # through unchanged, same as the sentence's spaces.
    assert ciphertext_flag_region.count("{") == 1
    assert ciphertext_flag_region.count("}") == 1
    assert ciphertext_flag_region.count("_") == flag.count("_")
