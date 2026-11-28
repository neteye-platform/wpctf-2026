# Unshift Happens — walkthrough

**Category:** reversing · **Target difficulty:** medium (to be confirmed by an
independent blind playtest — see note at the end)
**Flag:** `WPCTF{r0ll_b4ck_th3_c0ntr0ll3r_4nd_unsh1ft_th3_c0d3}`

## Handout

Players receive `unshift-happens.zip`:

- `controller` — stripped x86-64 ELF (the line controller / validator)
- `cycle.rec` — the recording of the last maintenance cycle
- `recording_format.md` — the external framing of `cycle.rec`

A remote instance (`socat` → the same binary) lets a player check a candidate
code, but it only answers *VALIDATED* / *MISMATCH*: it never leaks the flag.

## Idea

The controller loads the operator code into a register file of `L` bytes and
mutates it by replaying `N` recorded events. Only the **final state** is
persisted, not the code. Every event is a **bijection on the state** (no
information is lost — it is not a hash/checksum), so the cycle can be run
**backwards** from the final state to recover the original code, which is the
flag.

## Step 1 — Understand the container format

From `recording_format.md`: little-endian header `"UNSH"`, `version`,
`code_len L` (2..255), `num_events N`, then `L` bytes of `final_state`, then
`N` fixed-size event records of 3 bytes each (`opcode`, `arg_a`, `arg_b`). The
code itself is not stored.

## Step 2 — Recover the event semantics from the binary

Loading `controller` in a disassembler/decompiler and following the replay
loop, `apply_event` dispatches on the opcode. Seven operations show up, each
touching the register(s) selected by `arg_a` (/`arg_b`):

| opcode | operation                                | inverse                    |
|:------:|------------------------------------------|----------------------------|
| `0x01` | `state[a] ^= b`                          | same (XOR is self-inverse) |
| `0x02` | `state[a] = (state[a] + b) & 0xff`       | `- b`                      |
| `0x03` | `state[a] = rol8(state[a], b)`           | `ror8(., b)`               |
| `0x04` | `swap(state[a], state[b])`               | same                       |
| `0x05` | `state[a] ^= state[b]`                   | same (`b` untouched)       |
| `0x06` | `state[a] = (state[a]+state[b]) & 0xff`  | `state[a] -= state[b]`     |
| `0x07` | `OP_MIX` — composite two-register step (see below) | ordered inverse (see below) |

The six single-register / swap ops are straightforward. `0x07` is the one that
carries the challenge's extra reasoning step.

### The composite step (`0x07`, the key step)

For `x = state[a]`, `y = state[b]` with `a != b`, the forward step is:

```
x1 = (x + rol8(y, 1)) & 0xff      # (1) first register updated
y1 = y ^ rol8(x1, 3)              # (2) uses the UPDATED x1, not old x
state[a] = x1
state[b] = y1
```

The rotate amounts (1 and 3) are constants inside the routine — they are *not*
in the event bytes, so they must be read off the binary.

The reasoning the player has to reconstruct: **the two writes are dependent**.
Write (2) consumes `x1`, the value produced by write (1) in the *same* step —
not the old `x`. So there is a dependency order, and the inverse must respect
it. Given the committed pair `(x1, y1)`:

```
y = y1 ^ rol8(x1, 3)              # recover y first, using x1 that we still have
x = (x1 - rol8(y, 1)) & 0xff      # then recover x from x1 and the recovered y
```

`rol8(x1,3)` is known directly from the stored `x1`, so `y` comes out with no
guessing; then `rol8(y,1)` is known and `x` follows. The map on the `(x,y)`
pair is a bijection (verified exhaustively over all 65 536 pairs — see
`tools/test_unshift.py`). Getting the order wrong (trying to undo `x` before
`y`) fails, which is the point of the added step.

There is no VM/bytecode, no self-modifying code, and no anti-debug: dynamic
analysis (tracing the replay loop) is an equally valid route to the semantics
above.

## Step 3 — Invert the cycle

Parse `cycle.rec`, take `final_state`, and apply the inverse of every event
from the **last** to the **first**. The result is the operator code.

```bash
python3 exploit.py cycle.rec
# WPCTF{r0ll_b4ck_th3_c0ntr0ll3r_4nd_unsh1ft_th3_c0d3}
```

`exploit.py` (reference solver) uses only the public materials — it never reads
`flag.txt` and never imports the private generator. Optionally confirm the code
forward:

```bash
printf 'WPCTF{r0ll_b4ck_th3_c0ntr0ll3r_4nd_unsh1ft_th3_c0d3}\n' | ./controller cycle.rec
# MAINTENANCE CYCLE VALIDATED - controller state restored.
echo $?   # 0 only on VALIDATED; 1 on mismatch / wrong length / no input
```

Over TCP the process exit status is not delivered to the client, so a remote
check must inspect the printed message, not an exit code.

## On the solution space (avoid absolute claims)

Inverting the cycle is the **intended** path and the shortest reliable one, but
it is not the only conceivable approach: because each event is an algebraic
bijection, the whole cycle can also be modelled as a system of constraints over
the `L` code bytes and handed to a solver. Both routes rely only on the public
materials.

Patching the compare / success branch changes the printed message but does
**not** reveal the code: the flag is never present in the success path, it only
exists as the recovered input.

## Rebuilding (organizers)

```bash
./build.sh   # builds wpctf2026-challenges:unshift-happens and unshift-happens.zip
```

`tools/gen_recording.py` regenerates `cycle.rec` deterministically from
`flag.txt`. Generation is deterministic given **(seed, code length)**: a flag of
the same length always yields the same event sequence and only `final_state`
changes; a flag of a *different* length reshuffles the sequence too, because
register indices are drawn from `range(length)`. Seed is `0x554E5348`.
Minimum supported code length is 2 bytes (single-byte codes are not a valid
cycle for the two-register ops).

`tools/test_unshift.py` is the organizer regression harness (exhaustive
`OP_MIX` check, random round-trips, native controller-vs-emulator differential,
negative tests, and a handout-zip content/permission check). It is not shipped
to players. `build.sh` additionally aborts if the produced zip ever contains
anything other than the three expected public files.

## Difficulty note

The intended level is **medium**, but that is a design expectation, not a
measured result: this repository has not been through an independent blind
playtest (a tester with no access to sources or solution). Until that happens,
treat the difficulty as *to be confirmed*.
