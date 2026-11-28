#!/usr/bin/env python3
"""
Organizer regression harness for "MorphVM" (NOT shipped to players).

Builds build/morphvm from flag.txt with `make`, then checks:
  1. the flag in flag.txt is accepted;
  2. every single-byte mutation of the flag is rejected;
  3. wrong input lengths are rejected;
  4. the flag is not stored in plaintext in the binary;
  5. exploit.py recovers the flag from the stripped binary alone;
  6. a fresh copy built with another flag and seed is also solved.

Usage:  python3 tools/test_morphvm.py       (or `make test`)
Requires: gcc, make, python3. Exit status 0 == all tests passed.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "build" / "morphvm"
FLAG = (ROOT / "flag.txt").read_bytes().rstrip(b"\r\n")


def run_input(binary, value):
    return subprocess.run([str(binary)], input=value + b"\n",
                          capture_output=True, timeout=5)


def solve(binary, cwd=ROOT):
    return subprocess.run([sys.executable, str(ROOT / "exploit.py"), str(binary)],
                          cwd=cwd, capture_output=True, text=True, timeout=30)


def test_flag_accepted():
    proc = run_input(BINARY, FLAG)
    assert proc.returncode == 0, proc.stdout
    assert b"Accepted." in proc.stdout, proc.stdout


def test_single_byte_mutations_rejected():
    for pos in range(len(FLAG)):
        bad = bytearray(FLAG)
        bad[pos] = ord("X") if bad[pos] != ord("X") else ord("Z")
        proc = run_input(BINARY, bytes(bad))
        assert proc.returncode != 0, (pos, proc.stdout)
        assert b"Rejected." in proc.stdout, (pos, proc.stdout)


def test_wrong_lengths_rejected():
    for bad in (b"", FLAG[:-1], FLAG + b"x"):
        proc = run_input(BINARY, bad)
        assert proc.returncode != 0, bad
        assert b"Rejected." in proc.stdout, bad


def test_no_plaintext_flag():
    assert FLAG not in BINARY.read_bytes()


def test_exploit_recovers_flag():
    proc = solve(BINARY)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "Flag: " + FLAG.decode(), proc.stdout


def test_custom_flag_and_seed():
    custom = "WPCTF{1234567890abcdefghijklmno}"
    assert len(custom) == 32
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for directory in ("vm", "compiler"):
            shutil.copytree(ROOT / directory, tmp / directory,
                            ignore=shutil.ignore_patterns("program.h", "__pycache__"))
        shutil.copy2(ROOT / "Makefile", tmp / "Makefile")
        (tmp / "flag.txt").write_text(custom + "\n")
        build = subprocess.run(["make", "GEN_ARGS=--seed 0xdeadbeef"], cwd=tmp,
                               capture_output=True, text=True, timeout=60)
        assert build.returncode == 0, build.stderr
        binary = tmp / "build" / "morphvm"
        assert run_input(binary, custom.encode()).returncode == 0
        assert run_input(binary, FLAG).returncode != 0
        proc = solve(binary, cwd=tmp)
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == "Flag: " + custom, proc.stdout


def main():
    subprocess.run(["make", "-s", "all"], cwd=ROOT, check=True)
    tests = [(name, fn) for name, fn in globals().items()
             if name.startswith("test_") and callable(fn)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
        except AssertionError as exc:
            failed += 1
            print(f"[FAIL] {name}: {exc}")
        else:
            print(f"[ OK ] {name}")
    print(f"{len(tests) - failed}/{len(tests)} tests passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
