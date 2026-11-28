#!/usr/bin/env python3
"""
Organizer regression harness for "Unshift Happens" (NOT shipped to players).

Runs, against the actual C source and the Python emulator/solver:
  1. exhaustive OP_MIX bijection over all 65536 (x, y) pairs;
  2. random full-cycle round-trips (emulator forward -> solver inverse);
  3. native differential: compiled controller vs Python emulator for every
     opcode (the controller validates iff its forward matches the emulator);
  4. negative tests with message AND exit-code checks (per-position mutations,
     wrong lengths);
  5. R1 regression: single-byte code must fail fast with a clear error.

Usage:  python3 tools/test_unshift.py       (run from the challenge dir)
Requires: gcc, python3. Exit status 0 == all tests passed.
"""
import os
import random
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CHDIR = os.path.dirname(HERE)
sys.path.insert(0, HERE)   # gen_recording
sys.path.insert(0, CHDIR)  # exploit

import gen_recording as G  # noqa: E402
import exploit as S        # noqa: E402

MAGIC = b"UNSH"
ALL_OPS = [G.OP_XOR, G.OP_ADD, G.OP_ROL, G.OP_SWAP,
           G.OP_XORREG, G.OP_ADDREG, G.OP_MIX]

_fail = 0


def check(cond, msg):
    global _fail
    status = "ok  " if cond else "FAIL"
    if not cond:
        _fail += 1
    print(f"  [{status}] {msg}")
    return cond


def write_rec(path, code_len, final_state, events):
    with open(path, "wb") as f:
        f.write(MAGIC)
        f.write(struct.pack("<BBH", 1, code_len, len(events)))
        f.write(bytes(final_state))
        for (op, a, b) in events:
            f.write(struct.pack("<BBB", op, a, b))


def emulate(code, events):
    state = list(code)
    for (op, a, b) in events:
        G.apply_event(state, op, a, b)
    return bytes(state)


def run_controller(binary, rec_path, code_bytes):
    p = subprocess.run([binary, rec_path], input=code_bytes + b"\n",
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                        timeout=10)
    return p.returncode, p.stdout.decode(errors="replace")


def compile_controller(dst):
    src = os.path.join(CHDIR, "src", "controller.c")
    subprocess.run(["gcc", "-O2", "-std=c11", "-Wall", "-Wextra", "-s",
                    "-o", dst, src], check=True)


# ---------------------------------------------------------------- test 1
def test_mix_exhaustive():
    print("[1] OP_MIX bijection over all 65536 (x,y) pairs")
    bad = 0
    for x in range(256):
        for y in range(256):
            if x == y:
                # OP_MIX is only ever emitted with a != b; the pair test uses
                # two independent registers, so equal *values* are fine here.
                pass
            st = [x, y]
            G.apply_event(st, G.OP_MIX, 0, 1)         # forward
            fwd = tuple(st)
            S.invert(st, G.OP_MIX, 0, 1)              # solver inverse
            if tuple(st) != (x, y):
                bad += 1
    check(bad == 0, f"forward∘inverse == identity for all pairs "
                    f"({bad} mismatches)")
    # also confirm forward is injective (bijection) by counting distinct images
    images = set()
    for x in range(256):
        for y in range(256):
            st = [x, y]
            G.apply_event(st, G.OP_MIX, 0, 1)
            images.add(tuple(st))
    check(len(images) == 65536, f"forward is a bijection "
                                f"({len(images)}/65536 distinct images)")


# ---------------------------------------------------------------- test 2
def test_roundtrip_random():
    print("[2] random full-cycle round-trips (emulator -> solver)")
    rng = random.Random(0xC0FFEE)
    bad = 0
    for _ in range(2000):
        L = rng.randrange(2, 40)
        code = bytes(rng.randrange(256) for _ in range(L))
        events = G.gen_events(rng, L, rng.randrange(1, 400))
        final = list(emulate(code, events))
        state = list(final)
        for (op, a, b) in reversed(events):
            S.invert(state, op, a, b)
        if bytes(state) != code:
            bad += 1
    check(bad == 0, f"2000 random cycles invert exactly ({bad} failures)")


# ---------------------------------------------------------------- test 3
def test_native_differential(binary):
    print("[3] native differential: compiled controller vs Python emulator")
    rng = random.Random(0x1234)
    op_seen = set()
    disagree = 0
    false_pos = 0
    with tempfile.TemporaryDirectory() as td:
        rec = os.path.join(td, "d.rec")
        for _ in range(300):
            L = rng.randrange(2, 40)
            # printable bytes only, so the code survives a line-based read
            code = bytes(rng.randrange(0x20, 0x7f) for _ in range(L))
            events = G.gen_events(rng, L, rng.randrange(20, 400))
            op_seen.update(op for (op, _, _) in events)
            final = list(emulate(code, events))
            write_rec(rec, L, final, events)
            # the exact code must validate (native forward == emulator forward)
            rc, out = run_controller(binary, rec, code)
            if rc != 0 or "VALIDATED" not in out:
                disagree += 1
            # a one-byte-mutated code must be refused
            i = rng.randrange(L)
            m = bytearray(code)
            m[i] ^= 0x01
            if m[i] in (0x0a, 0x0d, 0x00):
                m[i] ^= 0x03
            rc2, out2 = run_controller(binary, rec, bytes(m))
            if rc2 == 0 or "refused the code" not in out2:
                false_pos += 1
    check(disagree == 0, f"controller validates the true code in all trials "
                         f"({disagree} disagreements)")
    check(false_pos == 0, f"controller refuses one-byte mutations "
                          f"({false_pos} false positives)")
    check(op_seen == set(ALL_OPS),
          f"all {len(ALL_OPS)} opcodes exercised (saw {sorted(op_seen)})")


# ---------------------------------------------------------------- test 4
def test_negative(binary):
    print("[4] negative tests: per-position mutations + wrong lengths "
          "(message + exit code)")
    with open(os.path.join(CHDIR, "flag.txt"), "rb") as f:
        flag = f.read().rstrip(b"\r\n")
    L = len(flag)
    rng = random.Random(7)
    with tempfile.TemporaryDirectory() as td:
        rec = os.path.join(td, "c.rec")
        events = G.gen_events(random.Random(0x554E5348), L, 300)
        final = list(emulate(flag, events))
        write_rec(rec, L, final, events)

        rc, out = run_controller(binary, rec, flag)
        check(rc == 0 and "VALIDATED" in out, "correct flag -> VALIDATED, rc=0")

        muts_ok = 0
        for i in range(L):
            m = bytearray(flag)
            d = rng.randrange(1, 256)
            m[i] = (m[i] + d) & 0xff
            if m[i] in (0x0a, 0x0d, 0x00):
                m[i] = (m[i] + 1) & 0xff
            rc_m, out_m = run_controller(binary, rec, bytes(m))
            if rc_m == 1 and "refused the code" in out_m:
                muts_ok += 1
        check(muts_ok == L,
              f"one mutation per position rejected, rc=1 ({muts_ok}/{L})")

        # wrong lengths -> length-mismatch branch, rc=1
        wl_ok = 0
        wrongs = [b"", flag[:-1], flag + b"X", b"A" * 1, b"A" * 10000]
        for w in wrongs:
            rc_w, out_w = run_controller(binary, rec, w)
            if rc_w == 1 and "expected" in out_w:
                wl_ok += 1
        check(wl_ok == len(wrongs),
              f"wrong lengths rejected, rc=1 ({wl_ok}/{len(wrongs)})")


# ---------------------------------------------------------------- test 5
def test_r1_single_byte():
    print("[5] R1 regression: single-byte code fails fast with a clear error")
    with tempfile.TemporaryDirectory() as td:
        fp = os.path.join(td, "flag.txt")
        outp = os.path.join(td, "x.rec")
        with open(fp, "wb") as f:
            f.write(b"A\n")
        try:
            p = subprocess.run([sys.executable,
                                os.path.join(HERE, "gen_recording.py"),
                                fp, outp],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               timeout=5)
            msg = p.stdout.decode(errors="replace")
            check(p.returncode != 0 and "out of range" in msg,
                  "1-byte flag -> generator exits with clear range error")
        except subprocess.TimeoutExpired:
            check(False, "1-byte flag -> generator hung (R1 not fixed)")


# ---------------------------------------------------------------- test 6
# expected public handout: name -> unix mode
EXPECTED_ZIP = {
    "controller": 0o755,
    "cycle.rec": 0o644,
    "recording_format.md": 0o644,
}
# no source / solver / flag / organizer material may ever appear in the handout
FORBIDDEN_ZIP = ("flag", "exploit", "gen_recording", "test_unshift",
                 "walkthrough", "hints", ".py", ".c", "build.sh",
                 "Dockerfile", ".git")


def assemble_zip(dst_zip, binary):
    """Rebuild the handout the same way build.sh does (no docker needed)."""
    import zipfile
    gen = os.path.join(HERE, "gen_recording.py")
    with tempfile.TemporaryDirectory() as td:
        rec = os.path.join(td, "cycle.rec")
        subprocess.run([sys.executable, gen,
                        os.path.join(CHDIR, "flag.txt"), rec],
                       stdout=subprocess.DEVNULL, check=True)
        members = [
            ("controller", binary, 0o755),
            ("cycle.rec", rec, 0o644),
            ("recording_format.md",
             os.path.join(CHDIR, "recording_format.md"), 0o644),
        ]
        with zipfile.ZipFile(dst_zip, "w", zipfile.ZIP_DEFLATED) as z:
            for name, path, mode in members:
                zi = zipfile.ZipInfo(name)
                zi.external_attr = mode << 16
                zi.compress_type = zipfile.ZIP_DEFLATED
                with open(path, "rb") as fh:
                    z.writestr(zi, fh.read())


def assert_zip(zip_path, label):
    import zipfile
    with zipfile.ZipFile(zip_path) as z:
        infos = z.infolist()
    names = sorted(i.filename for i in infos)
    check(names == sorted(EXPECTED_ZIP),
          f"{label}: contains exactly {sorted(EXPECTED_ZIP)} (got {names})")
    leaks = [n for n in names if any(f in n for f in FORBIDDEN_ZIP)]
    check(not leaks, f"{label}: no private/source/flag material ({leaks})")
    perm_bad = []
    for i in infos:
        mode = (i.external_attr >> 16) & 0o777
        want = EXPECTED_ZIP.get(i.filename)
        if want is not None and mode != want:
            perm_bad.append(f"{i.filename}={oct(mode)} want {oct(want)}")
    check(not perm_bad, f"{label}: permissions normalized ({perm_bad})")


def test_zip_contents(binary):
    print("[6] handout zip: exact contents, perms, no leaked material")
    real = os.path.join(CHDIR, "unshift-happens.zip")
    if os.path.exists(real):
        assert_zip(real, "shipped unshift-happens.zip")
    else:
        print("      (no built artifact present; validating an equivalently "
              "assembled zip)")
        with tempfile.TemporaryDirectory() as td:
            zp = os.path.join(td, "unshift-happens.zip")
            assemble_zip(zp, binary)
            assert_zip(zp, "assembled handout")


def main():
    print(f"challenge dir: {CHDIR}")
    with tempfile.TemporaryDirectory() as td:
        binary = os.path.join(td, "controller")
        print("[*] compiling controller.c ...")
        compile_controller(binary)
        test_mix_exhaustive()
        test_roundtrip_random()
        test_native_differential(binary)
        test_negative(binary)
        test_r1_single_byte()
        test_zip_contents(binary)
    print()
    if _fail:
        print(f"RESULT: {_fail} check(s) FAILED")
        sys.exit(1)
    print("RESULT: all checks passed")


if __name__ == "__main__":
    main()
