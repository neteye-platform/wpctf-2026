#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import tomli
from pathlib import Path

from PIL import Image

from cipher import CIPHERS, key_shifts, minimal_period_shifts, recover_key

CHALLENGE_DIR = Path(__file__).resolve().parent
FLAG_RE = re.compile(r"^WPCTF\{[^}]+\}$")
FLAG_PREFIX = "WPCTF"


def load_config() -> dict:
    with open(CHALLENGE_DIR / "challenge.toml", "rb") as f:
        return tomli.load(f)


def load_flag() -> str:
    flag = (CHALLENGE_DIR / "flag.txt").read_text().strip()
    if not FLAG_RE.match(flag):
        raise ValueError(f"flag.txt does not look like WPCTF{{...}}: {flag!r}")
    return flag


def submitted_decoy_flag(decoy_passphrase: str) -> str:
    """The flag string a player gets by wrapping the decoy passphrase in
    the `WPCTF` flag format (the decoy itself supplies the braces, e.g.
    `{4_v3ry_34sy_ch4ll3ng3}` -> `WPCTF{4_v3ry_34sy_ch4ll3ng3}`)."""
    body = decoy_passphrase.strip()
    if len(body) >= 2 and body.startswith("{") and body.endswith("}"):
        body = body[1:-1]
    return f"{FLAG_PREFIX}{{{body}}}"


def check_decoy_invariant(flag: str, decoy_passphrase: str) -> None:
    """Invariant: the decoy passphrase, submitted in flag format
    (`WPCTF` + the decoy's braces), must never equal the real flag. If it
    did, a player could score straight off the metadata decoy without
    solving anything (see walkthrough.md, Step 1)."""
    submitted = submitted_decoy_flag(decoy_passphrase)
    if submitted == flag:
        raise ValueError(
            "decoy invariant violated: submitting WPCTF + decoy passphrase "
            f"({submitted!r}) would equal the real flag -- change "
            "`decoy.passphrase` in challenge.toml or rotate flag.txt"
        )


def build_ciphertext(config: dict, flag: str) -> tuple[str, str, str]:
    cipher_cfg = config["cipher"]
    algorithm, key, alphabet = (
        cipher_cfg["algorithm"],
        cipher_cfg["key"],
        cipher_cfg["alphabet"],
    )
    if algorithm not in CIPHERS:
        raise ValueError(f"unknown cipher algorithm: {algorithm!r}")
    encrypt, decrypt = CIPHERS[algorithm]

    template = config["message"]["template"]
    sentence = template.split("{flag}")[0]

    plaintext = template.format(flag=flag)
    ciphertext = encrypt(plaintext, key, alphabet)

    self_check(plaintext, ciphertext, sentence, flag, key, alphabet, decrypt)
    return plaintext, ciphertext, sentence


def self_check(
    plaintext: str,
    ciphertext: str,
    sentence: str,
    flag: str,
    key: str,
    alphabet: str,
    decrypt,
) -> None:
    if decrypt(ciphertext, key, alphabet) != plaintext:
        raise AssertionError("self-check failed: decrypt(encrypt(x)) != x")

    # Compare keystreams rather than key strings: a key with internal
    # repetition (e.g. "WPWP") reduces to the same keystream as "WP", and
    # recover_key() deliberately returns the shortest repeating period, so
    # the two are equivalent even though the strings differ. This also
    # covers `key`'s own coincidental short period (its first 4 characters
    # falsely look like a period-3 key, by design -- see challenge.toml):
    # the full sentence crib is long enough to extend past that coincidence
    # and let recover_key() find the true, longer period underneath it.
    recovered = recover_key(sentence, ciphertext, alphabet)
    expected = minimal_period_shifts(key_shifts(key, alphabet))
    got = minimal_period_shifts(key_shifts(recovered, alphabet))
    if got != expected:
        raise AssertionError(
            f"self-check failed: known-plaintext recovery got {recovered!r}, "
            f"expected a key equivalent to {key!r} -- the intended easy solve "
            "path is broken"
        )

    # A substring scan over the whole ciphertext false-positives on any
    # flag fragment that happens to coincide with the (unrelated) crib
    # text elsewhere in the ciphertext. What actually matters is whether
    # the encryption left any flag character unchanged *at its own final
    # position* in the ciphertext (e.g. because the shift there is 0 mod
    # 36) -- that is a genuine leak. `{`, `}` and `_` are never part of
    # the `alnum` alphabet, so they always pass through unchanged by
    # design (the `isalnum()` guard below already skips them).
    flag_start = plaintext.find(flag)
    if flag_start == -1:
        raise AssertionError("self-check failed: flag not found verbatim in plaintext")
    for offset, (p_ch, c_ch) in enumerate(
        zip(flag, ciphertext[flag_start : flag_start + len(flag)])
    ):
        if p_ch.isalnum() and p_ch.lower() == c_ch.lower():
            raise AssertionError(
                f"self-check failed: flag character {p_ch!r} at position {offset} "
                "leaks verbatim into the ciphertext"
            )

    print("[generate] self-check passed: round-trip OK, key recoverable, no leak")


def steghide_embed(cover: Path, payload: Path, passphrase: str, dest: Path) -> None:
    if shutil.which("steghide") is None:
        raise RuntimeError("steghide is not installed (see README.md)")
    subprocess.run(
        [
            "steghide",
            "embed",
            "-cf", str(cover),
            "-ef", str(payload),
            "-sf", str(dest),
            "-p", passphrase,
            "-Z",
            "-f",
            "-q",
        ],
        check=True,
    )


def steghide_extract(stego: Path, passphrase: str) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.bin"
        subprocess.run(
            [
                "steghide", "extract",
                "-sf", str(stego),
                "-p", passphrase,
                "-xf", str(out),
                "-f",
            ],
            check=True,
            capture_output=True,
        )
        return out.read_bytes()


def inject_comment(path: Path, comment: str) -> None:
    data = path.read_bytes()
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG file (missing SOI marker)")
    payload = comment.encode("ascii")
    segment = b"\xff\xfe" + (len(payload) + 3).to_bytes(2, "big") + payload + b"\x00"
    path.write_bytes(data[:2] + segment + data[2:])


def verify_artifact(path: Path, passphrase: str, ciphertext: str, decoy: str, flag: str) -> None:
    extracted = steghide_extract(path, passphrase).decode()
    if extracted != ciphertext:
        raise AssertionError("verify failed: extracted payload != expected ciphertext")

    raw = path.read_bytes()
    if decoy.encode("ascii") not in raw:
        raise AssertionError("verify failed: decoy comment not found in artifact")
    if flag.encode() in raw:
        raise AssertionError("verify failed: real flag appears verbatim in artifact bytes")

    with Image.open(path) as im:
        im.verify()

    print("[generate] artifact verification passed: extraction, decoy, no-leak, valid JPEG")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    config = load_config()
    flag = load_flag()

    # Hard gate before anything releasable is produced: the decoy must
    # never be directly submittable as the flag.
    check_decoy_invariant(flag, config["decoy"]["passphrase"])

    plaintext, ciphertext, crib = build_ciphertext(config, flag)
    print(f"[generate] plaintext:  {plaintext}")
    print(f"[generate] ciphertext: {ciphertext}")

    decoy_cfg = config["decoy"]
    decoy_comment = decoy_cfg["comment_template"].format(passphrase=decoy_cfg["passphrase"])

    output_path = args.output or (CHALLENGE_DIR / config["output"]["artifact"])
    output_path.parent.mkdir(parents=True, exist_ok=True)

    cover = CHALLENGE_DIR / config["image"]["source"]

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        payload = tmp_dir / config["output"]["payload_name"]
        embedded = tmp_dir / "embedded.jpg"

        payload.write_text(ciphertext)
        steghide_embed(cover, payload, decoy_cfg["passphrase"], embedded)
        inject_comment(embedded, decoy_comment)

        verify_artifact(embedded, decoy_cfg["passphrase"], ciphertext, decoy_comment, flag)
        shutil.copyfile(embedded, output_path)

    print(f"[generate] wrote {output_path}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print(f"[generate] BUILD FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
