# MorphVM: walkthrough

**Category:** reversing · **Difficulty:** hard
**Flag:** `WPCTF{My_Vm_h4s_1d3Nti7y_i5sU3s}`

## Handout

Players receive `morphvm.zip`, which contains only `morphvm`, a stripped,
dynamically linked x86-64 ELF. There is no remote instance: the binary prints
`Accepted.` or `Rejected.` and that's it.

## Idea

`morphvm` is a bytecode VM with 16 opcodes and 16 32-bit registers. What makes
it hard is that the VM keeps a **physical → semantic opcode table**, and the
`MORPH` instruction reshuffles that whole table. So the same opcode byte means
`LI` in one place, `MOV` a few instructions later and `MUL` after that. The
program runs 24 `MORPH`s. 16 of them use constant keys and can be followed
statically. The other 8 are keyed with **the four flag bytes the stage just
validated**, so the next stage can't be decoded until the current one is
solved.

Each stage's check is a chain of bijective 32-bit operations, so it can be
inverted exactly. Solve a stage, feed its bytes back to get the next opcode
table, and repeat eight times.

## Step 1: First look

```
$ ./morphvm
MorphVM :: enter flag > test
Rejected.
```

`strings` shows the prompt and the two verdicts, but no flag. In the
decompiler, `main` reads a line with `fgets`, strips the newline, rejects
anything that isn't exactly **32 bytes** and passes the buffer to a function
(`run_vm` from here on) that decides the verdict.

## Step 2: Find the VM image and its format

`run_vm` starts by comparing a global byte array against the 8-byte magic
`MVMBLOB1`, and then reads:

| offset | size | content |
|---|---|---|
| 0 | 8 | magic `MVMBLOB1` |
| 8 | 16 | initial opcode table: `table[physical] = semantic` |
| 24 | 4 | instruction count, little endian (389 here) |
| 28 | 8 × count | instructions |

Each instruction is 8 bytes: `opcode, a, b, reserved, imm32 (LE)`. Registers
`a` and `b` must be below 16 and the opcode below 16, otherwise the input is
rejected. Searching the file for `MVMBLOB1` gives the image offset, so it can
be carved straight out of the ELF.

## Step 3: Recover the semantics of the dispatcher

The main loop fetches an instruction, looks up `table[opcode]` and switches on
the result (a jump table in the binary). Going through the 16 cases gives the
**semantic** instruction set:

| id | name | effect |
|---|---|---|
| 0 | `HALT` | accept iff `r15 == 0`, exactly 9 `CHECK`s ran and this is the last instruction |
| 1 | `LI` | `ra = imm` |
| 2 | `READ` | `ra = input[imm]` (one byte) |
| 3 | `MOV` | `ra = rb` |
| 4–7 | `XOR` `ADD` `SUB` `MUL` | `ra = ra op rb` (mod 2³²) |
| 8, 9 | `ROL` `ROR` | `ra = rotate(ra, imm)` |
| 10, 11 | `OR` `AND` | `ra = ra op rb` |
| 12 | `CHECK` | `r15 \|= ra ^ imm` |
| 13 | `MORPH` | shuffle the opcode table with key `ra ^ imm` |
| 14 | `JNZ` | `if ra != 0: pc += (int32)imm` |
| 15 | `SHL` | `ra <<= imm` |

The interesting one is `MORPH`. It's a Fisher–Yates shuffle of the 16-entry
table driven by xorshift32 (`x ^= x << 13; x ^= x >> 17; x ^= x << 5`),
seeded with `key ^ 0x9E3779B9`, swapping `table[i]` with `table[x % (i + 1)]`
for `i = 15..1`. Re-implement it exactly. Being off by one in the loop bounds
gives a disassembly that falls apart after the first `MORPH`.

## Step 4: Write a disassembler that follows the table

A plain linear disassembly that uses only the initial table goes wrong after
instruction 17. Instead, keep the current table and the values of the
registers you can know without the input (constants from `LI`, and what's
computed from them), and apply each `MORPH` as you go. Stage 0 then reads as
follows. The `phys` column is the raw opcode byte; look at `7` and `9`:

```
  3  phys 15  READ  r0  r0  0x00000000     ; r0 = input[0]
  4  phys 11  ROL   r0  r0  0x00000008
  5  phys 15  READ  r1  r0  0x00000001
  6  phys  1  OR    r0  r1                 ; ... r0 = input[0..3], big endian
 ...
 13  phys  9  MOV   r2  r0                 ; r2 = packed word
 14  phys  7  LI    r8  r0  0x79232734
 15  phys  7  LI    r9  r0  0x5f550745
 16  phys 14  XOR   r8  r9
 17  phys  4  MORPH r8  r0  0xb02b11fc     ; constant key: r8 is known
 18  phys  7  MOV   r3  r2                 ; phys 7 is no longer LI
 19  phys  0  LI    r7  r0  0x0b929fb3
 20  phys  9  XOR   r3  r7                 ; phys 9 is no longer MOV
 21  phys  0  LI    r7  r0  0x3ccc3d85
 22  phys  4  MUL   r3  r7
 23  phys  5  ROL   r3  r0  0x0000001c
 24  phys  0  LI    r7  r0  0x597eee98
 25  phys 15  ADD   r3  r7
 26  ...          LI/LI/XOR/MORPH          ; second constant-key MORPH
 30  ...          XOR, ROR, MUL, SUB, ROL, ADD on r3
 40  ...          XOR/MUL/ROL/XOR on r10   ; rolling checksum
 46  phys  1  CHECK r3  r0  0x91ae130d
 47  phys 15  JNZ   r15 r0  0x00000002     ; mismatch -> trap HALT at 50
 48  phys  0  MORPH r2  r0  0xb5cb6afe     ; key depends on the flag bytes!
 49  phys 13  JNZ   r14 r0  0x00000001     ; r14 == 1: always skip the trap
 50  (HALT, encoded for the old table)
 51  ...                                   ; stage 1, only decodable once
                                           ; r2 of stage 0 is known
```

Every stage has the same shape:

1. Pack four input bytes, big endian, into `r2`.
2. Run a constant-key `MORPH`, then `r3 = r2` and a chain of `XOR`, `MUL` by an
   odd constant, `ROL`, `ADD`, a second constant-key `MORPH`, `XOR`, `ROR`,
   `MUL`, `SUB`, `ROL`, `ADD`.
3. Mix `r2` into the rolling checksum `r10`.
4. `CHECK r3, expected`. On a mismatch `r15` becomes non-zero, `JNZ` jumps to
   a `HALT` and the input is rejected.
5. `MORPH r2, imm`: the table for the next stage depends on the real flag
   bytes. With a wrong guess, everything after this point decodes as garbage.

After stage 7, a final `CHECK r10` validates the rolling checksum, followed by
`HALT`.

## Step 5: Invert one stage

Every operation applied to `r3` is a bijection on 32-bit values, so the check
has exactly one solution. Walk the recorded operations backwards from the
`CHECK` immediate:

| forward | inverse |
|---|---|
| `x ^= c` | `x ^= c` |
| `x += c` | `x -= c` |
| `x -= c` | `x += c` |
| `x *= c` (`c` odd) | `x *= c⁻¹ mod 2³²`, i.e. `pow(c, -1, 2**32)` |
| `rol(x, n)` | `ror(x, n)` |
| `ror(x, n)` | `rol(x, n)` |

Inverting stage 0 gives `0x57504354`, which is `WPCT`. That matches the flag
format, a good sign that the disassembler is right. Stage 1 must start with
`F{`.

## Step 6: Chain the stages

Write the recovered four bytes into a 32-byte buffer and **execute** the
stage, for example by emulating it with that buffer as input, so the
flag-dependent `MORPH r2` produces the right table. Then decode and invert the
next stage the same way. After eight rounds:

```
stage 0: recovered b'WPCT' (0x57504354)
stage 1: recovered b'F{My' (0x467b4d79)
stage 2: recovered b'_Vm_' (0x5f566d5f)
stage 3: recovered b'h4s_' (0x6834735f)
stage 4: recovered b'1d3N' (0x3164334e)
stage 5: recovered b'ti7y' (0x74693779)
stage 6: recovered b'_i5s' (0x5f693573)
stage 7: recovered b'U3s}' (0x5533737d)
Flag: WPCTF{My_Vm_h4s_1d3Nti7y_i5sU3s}
```

`exploit.py` does all of the above from the stripped binary alone:

```
python3 exploit.py morphvm --verbose
```

## Other approaches

- **Symbolic execution per stage.** Once a stage is decoded, its check is a
  32-bit bitvector equation in four unknown bytes, which Z3 solves instantly.
  Symbolically executing the whole binary (e.g. with angr) is likely to
  struggle: every input-dependent `MORPH` makes the dispatch table symbolic.
- **Brute force per stage.** Each stage depends only on its own four bytes
  once the previous stages are known, so 95⁴ ≈ 8·10⁷ printable candidates per
  stage is feasible in a compiled emulator (seconds to minutes). It's too slow
  in pure Python, and it still needs the correct emulator from steps 3 and 4.
- **Running the binary as an oracle** doesn't help. It only says
  `Accepted.`/`Rejected.` at the end, and a wrong stage halts with no output
  that tells you which stage failed.

## Organizer notes

| path | purpose |
|---|---|
| `flag.txt` | the flag, exactly 32 bytes, `WPCTF{...}` |
| `compiler/isa.py` | ISA shared by the generator (opcodes, `MORPH`) |
| `compiler/build.py` | assembles the bytecode from the flag into `vm/program.h` |
| `vm/vm.c` | the VM and input handling, includes the generated `program.h` |
| `Makefile` | local build: `build/morphvm` |
| `Dockerfile.build` | pinned container build used by `build.sh` |
| `build.sh` | builds the binary in the container and packages `morphvm.zip` |
| `exploit.py` | reference solver, works on the stripped binary only |
| `tools/test_morphvm.py` | regression harness (`make test`) |

- `./build.sh` compiles in `gcc:14.2.0-bookworm` and fails if the binary
  rejects `flag.txt` or contains the flag in plaintext. The zip holds only
  `morphvm`.
- To change the flag, edit `flag.txt`; it must stay exactly 32 bytes. The
  generator seed (default `0xB17AD35E`) randomizes the initial table, stage
  constants, `MORPH` keys and checksum: `make -B GEN_ARGS="--seed 0x1234"`
  for a local build. `build.sh` always uses the default seed.
- `make test` builds locally and checks acceptance, all single-byte mutations,
  wrong lengths, no plaintext flag, the solver, and a rebuild with another
  flag and seed. It needs only gcc, make and Python 3.
- To make it harder: hide the `MVMBLOB1` header, use computed-goto dispatch, or
  replace the bijective stage function with one that needs a constraint
  solver. Avoid arbitrary anti-debugging: it makes the task more tedious, not
  more interesting.
