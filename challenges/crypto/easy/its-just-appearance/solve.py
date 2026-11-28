#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from cipher import vigenere_decrypt, recover_key

FLAG_RE = re.compile(r"WPCTF\{[^}]+\}")
SENTENCE = "the flag for this challenge is "
DECOY_RE = re.compile(re.escape(SENTENCE) + r"(\{[^}]+\})")
ALPHABET = "alnum"


def read_decoy(jpeg_path: Path) -> str:
    data = jpeg_path.read_bytes()
    match = DECOY_RE.search(data.decode("latin-1"))
    if not match:
        raise RuntimeError("no decoy passphrase found in the image metadata")
    return match.group(1)


def steghide_extract(jpeg_path: Path, passphrase: str) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "message.txt"
        subprocess.run(
            [
                "steghide", "extract",
                "-sf", str(jpeg_path),
                "-p", passphrase,
                "-xf", str(out),
                "-f",
            ],
            check=True,
            capture_output=True,
        )
        return out.read_text()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("image", type=Path)
    parser.add_argument("--flag-file", type=Path)
    args = parser.parse_args()

    decoy = read_decoy(args.image)
    print(f"[solve] decoy passphrase found in metadata: {decoy}")

    ciphertext = steghide_extract(args.image, decoy)
    print(f"[solve] hidden payload:      {ciphertext}")

    key = recover_key(SENTENCE, ciphertext, ALPHABET)
    print(f"[solve] recovered key:       {key}")

    plaintext = vigenere_decrypt(ciphertext, key, ALPHABET)
    print(f"[solve] decrypted plaintext: {plaintext}")

    flag_match = FLAG_RE.search(plaintext)
    if not flag_match:
        print("[solve] FAILED: no WPCTF{...} flag found in plaintext", file=sys.stderr)
        return 1
    flag = flag_match.group(0)
    print(f"[solve] flag:                {flag}")

    if args.flag_file:
        expected = args.flag_file.read_text().strip()
        if flag != expected:
            print(
                f"[solve] FAILED: recovered flag {flag!r} != expected {expected!r}",
                file=sys.stderr,
            )
            return 1
        print("[solve] matches flag.txt")

    return 0


if __name__ == "__main__":
    sys.exit(main())
