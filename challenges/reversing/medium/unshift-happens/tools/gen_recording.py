#!/usr/bin/env python3
"""
Organizer-only tool. NOT shipped to players.

Generates cycle.rec from the operator code (the flag). Generation is
deterministic given (seed, code length): the same flag length always yields the
same event sequence, and only `final_state` reflects the actual flag bytes.
Changing the flag to a DIFFERENT length reshuffles the sequence too, because
register indices are drawn from range(length). The recording never stores the
code itself.

Usage:
    python3 gen_recording.py <flag.txt> <out.rec> [num_events] [seed]
"""
import random
import struct
import sys

MAGIC = b"UNSH"
VERSION = 1
MIN_CODE_LEN = 2  # two-register ops (incl. OP_MIX) need two distinct indices

OP_XOR, OP_ADD, OP_ROL, OP_SWAP, OP_XORREG, OP_ADDREG, OP_MIX = range(1, 8)

# ops that consume two distinct register indices (a != b)
TWO_REG_OPS = (OP_SWAP, OP_XORREG, OP_ADDREG, OP_MIX)


def rol8(x, k):
    k &= 7
    if k == 0:
        return x
    return ((x << k) | (x >> (8 - k))) & 0xFF


def apply_event(state, op, a, b):
    if op == OP_XOR:
        state[a] ^= b
    elif op == OP_ADD:
        state[a] = (state[a] + b) & 0xFF
    elif op == OP_ROL:
        state[a] = rol8(state[a], b)
    elif op == OP_SWAP:
        state[a], state[b] = state[b], state[a]
    elif op == OP_XORREG:
        state[a] ^= state[b]
    elif op == OP_ADDREG:
        state[a] = (state[a] + state[b]) & 0xFF
    elif op == OP_MIX:
        # composite: second write uses the UPDATED first register (see solver)
        x, y = state[a], state[b]
        x1 = (x + rol8(y, 1)) & 0xFF
        y1 = y ^ rol8(x1, 3)
        state[a], state[b] = x1, y1
    else:
        raise ValueError(f"bad op {op}")


def gen_events(rng, length, count):
    events = []
    for _ in range(count):
        op = rng.choice(
            [OP_XOR, OP_ADD, OP_ROL, OP_SWAP,
             OP_XORREG, OP_ADDREG, OP_MIX]
        )
        a = rng.randrange(length)
        if op in TWO_REG_OPS:
            b = rng.randrange(length)
            while b == a:            # keep two-register ops invertible
                b = rng.randrange(length)
        elif op == OP_ROL:
            b = rng.randrange(1, 8)  # rotation of 1..7 bits
        else:
            b = rng.randrange(256)   # XOR / ADD constant
        events.append((op, a, b))
    return events


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)

    flag_path, out_path = sys.argv[1], sys.argv[2]
    num_events = int(sys.argv[3]) if len(sys.argv) > 3 else 300
    seed = int(sys.argv[4]) if len(sys.argv) > 4 else 0x554E5348  # "UNSH"

    with open(flag_path, "rb") as f:
        code = f.read().rstrip(b"\r\n")
    length = len(code)
    if not (MIN_CODE_LEN <= length <= 255):
        raise SystemExit(
            f"code length {length} out of range ({MIN_CODE_LEN}..255); "
            f"single-byte codes are not a valid cycle"
        )

    rng = random.Random(seed)
    events = gen_events(rng, length, num_events)

    # run forward on the real code to obtain the persisted final state
    state = list(code)
    for (op, a, b) in events:
        apply_event(state, op, a, b)
    final_state = bytes(state)

    with open(out_path, "wb") as f:
        f.write(MAGIC)
        f.write(struct.pack("<BBH", VERSION, length, num_events))
        f.write(final_state)
        for (op, a, b) in events:
            f.write(struct.pack("<BBB", op, a, b))

    print(f"[+] wrote {out_path}: len={length} events={num_events} seed={seed:#x}")
    print(f"[+] final_state = {final_state.hex()}")


if __name__ == "__main__":
    main()
