# ADR-0003: Drop the render callback; GOT hijack plus an execve-blocking seccomp filter forces a read-the-file ROP

- **Status:** Accepted (partially supersedes `ADR-0001` move 4 / build flags / no-libc property; amends `ADR-0002` handout contents)
- **Date:** 2026-10-28
- **Deciders:** marco-zan
- **Component:** `cellarkeeper` binary (record layout, build flags, seccomp) + player handout
- **Impact:** Challenge-wide (win mechanic, difficulty band, handout contents, ADR-0001/0002 amendments)

## TL;DR

> `ADR-0001` ends by handing the player a named sink: retarget `render` to `print_flag_report` and win. This cohort is seasoned, and that last step is a gift. We chose to delete `render` (and `print_flag_report`) entirely, move to partial RELRO so the GOT stays writable, and make the win a hijack of `exit@GOT` into the libc gadgets — while an in-binary seccomp filter blocks `execve`/`execveat`, which kills `system("/bin/sh")` and every one-gadget and forces a genuine `open`/`read`/`write` chain against `/app/flag.txt`. Reachability was verified against the pinned glibc 2.39 `libc.so.6` before deciding (gadget and `environ` inventory below), and the handout now ships `libc.so.6` + `ld-linux-x86-64.so.2`. Moves 1–3 of the chain — the heap leak, the safe-link forge, the two-free consume — are untouched: this challenge stays a tcache-poisoning challenge, now at ⭐⭐⭐⭐.

## Context

Owner review of the built challenge: the exploit "stands on the renderer pointer swapped for `print_flag_report`", and for seasoned players that final swap undersells the poisoning that earned the write. Removing the function pointer removes the binary's only code pointer, so any win must reach libc — a real leak, a real write target, a real chain. `ADR-0001`'s no-libc property dies with `render`; that is accepted. Two further owner decisions shape this ADR: no hint line in the README about the seccomp filter (discovery via `strace` is fair game), and no blocking of `write` to fd 1 (rejected: `dup2` gymnastics are flavorless busywork, not skill).

One design trap had to be closed before approving: blocking `execve` without a stack-write path makes the challenge **unsolvable** — `system()` dies but a ROP chain needs stack control the old primitives don't give. The fix is that the existing arbitrary-write primitive can already write to the stack once a stack address leaks, and one leaks cleanly (see Verification). The chain below was gadget-checked against the exact deployed `libc.so.6`, not assumed.

## System Context / Component Relationships

| Other component or boundary | Relationship to scoped component | Interface and direction |
|---|---|---|
| Solver (player) | Upstream, untrusted | TCP menu; ships-with-handout `libc.so.6` + `ld.so` for local testing (pwninit); `strace` for seccomp discovery |
| glibc 2.39 (pinned, named by the solve) | Scope depends on it | allocator semantics as before; **now also** GOT slots, `environ`, and gadget offsets from the shipped libc |
| Kernel seccomp | Depends on scope | filter installed by `main()` via `prctl(PR_SET_NO_NEW_PRIVS)` + `seccomp(SECCOMP_SET_MODE_FILTER)`; per-connection child only (socat forks before exec) |
| GOT (partial RELRO, writable after lazy binding) | In scope | `exit@GOT` is the hijack slot; any imported libc slot (`free@GOT`, `write@GOT`, …) is a readable leak slot |

## Decision

**Delete `render`/`print_flag_report`; partial RELRO; in-binary seccomp blocks `execve`/`execveat`; win = `exit@GOT` → placed ROP/SROP chain performing `open`/`read`/`write` on `/app/flag.txt`.**

- **Binary changes (code to follow this ADR; not yet made).** `struct cask` loses `render` and keeps 64-byte stride (`char label[40]; uint64_t note_len; char *note; uint64_t _pad`) so every record stays a 16-aligned tcache landing. `view` prints `label` + raw note bytes directly (no dispatch). `print_flag_report` deleted; the `/app/flag.txt` string leaves the binary (README states the path — standard, not a hint). Option 6 calls `exit(0)` so both `6` and stdin EOF fire `exit@GOT`.
- **Build flags.** `-no-pie -fstack-protector-all -O0 -Wl,-z,relro` — **`-z now` dropped** (that is what makes the GOT writable); canary, NX, no-PIE, not stripped unchanged. `checksec`: Partial RELRO.
- **Seccomp filter.** ~15 lines at top of `main()`: `prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)`, then a BPF filter returning `SECCOMP_RET_ERRNO|EPERM` for x86_64 `execve` (59) and `execveat` (322), `SECCOMP_RET_ALLOW` otherwise. `rt_sigreturn` stays allowed (SROP path). Visible in `strace`; **no README hint** (owner).
- **Intended chain.** Moves 1–3 verbatim from `ADR-0001` (heap-key leak, forge, two-free consume). Then:
  4. **libc leak.** Poison `note` to `&free@GOT`; `note_len = 8`; `view` → real libc address → libc base.
  5. **Stack leak.** Poison `note` to `&environ` (`libc + 0x20bd58`); `view` → envp pointer on the server stack; offset to the `read_long` frame is a fixed delta (same binary, shipped `ld`/`libc`, socat's minimal env — player measures locally).
  6. **Place the chain.** Poison `note` to the return-address slot of `read_long`'s `exit(0)` frame; `edit` writes chain bytes there (the arbitrary-write primitive, ≤ 0x68 per write, advanceable across writes).
  7. **Arm and fire.** Poison `note` to `exit@GOT`; `edit` 8 bytes = `ret` (`libc + 0x28a92`). Close (or choose 6) → `exit` slides into the placed chain → ORW → flag bytes on stdout.
  - **Verified 2.39 gadget inventory** (pinned image `libc.so.6`, pwntools `ROP`): `ret @ 0x28a92`, `pop rax ; ret @ 0xdd337`, `pop rdi ; ret @ 0x10c08d`, `pop rsi ; ret @ 0x110b7d`, `syscall ; ret @ 0x99096`, `pop rsp ; ret @ 0x3c068`; **no** `pop rdx`, **no** `xchg rax, rsp` / `mov rsp, rsi` (pivots dead by design — step 6 replaces them). Two working ORW styles, both left to the player: **SROP** (`pop rax(15); syscall` → sigreturn frames give full register control; ≥ 3 frames for open/read/write), or the **rdx-poor loop** (`rdx = 10` survives `strtol` and all syscalls → `read`/`write` in 10-byte chunks, `pop rax` sets syscall numbers).
- **Handout (amends `ADR-0002`).** Player zip: `README.md`, `cellarkeeper`, `libc.so.6`, `ld-linux-x86-64.so.2` — extracted from the digest-pinned image. `.zipignore` still excludes `flag.txt`; flag mechanics unchanged.

## Alternatives Considered

| Option | Why it was not chosen |
|---|---|
| Plain option-2 without seccomp: `exit@GOT → system(c->note)`, `"/bin/sh"` in a label | The obvious 3-line win; owner wants the chain forced, not gifted |
| Block `execve` **and** `write(1)` | Forces `dup2`/socket-fd work — busywork, not skill (owner: "No don't block") |
| Stack pivot via `xchg rax, rsp` / `mov rsp, rsi` | Neither exists in the pinned 2.39 libc (verified); return-address overwrite on the leaked stack replaces pivots anyway |
| House of Apple / `_IO` FILE hijack | 2.39 vtable checks killed the classic forms; also redundant when arbitrary read/write already exist |
| Keep `render`, make the swap "harder" (encoded/tagged pointer) | Security theater: busywork, no new skill |
| PIE back on | Would need a binary leak for `read_long`-frame math; two new mechanics where this adds one |

## Consequences

- **Positive:** every step is now earned (three leaks, multi-poison budgeting, gadget work, seccomp discovery); `nm` no longer telegraphs the sink (`ADR-0001`'s accepted negative is resolved); the poisoning core — this challenge's actual lesson — is untouched.
- **Negative / trade-offs:** ⭐⭐⭐⭐, past `ADR-0001`'s budget for this slot — accepted, owner called the cohort seasoned; local testing now requires pwninit (or manual `ld` preload) with the shipped libc, so `ADR-0001` Validation §3 ("passes on host glibc 2.43") no longer applies; handout grows ~3 MB; stack-delta step 5 has a small brute-force component (env-size variance) — acceptable remote-cheap, and sigreturn-free players don't need step 5's precision beyond the return-address slot.

## Validation / How This Is Verified

1. `checksec` → Partial RELRO, canary, NX, no PIE, not stripped; `exploit/check_seccomp.py` → static scan of the handout binary's BPF program (arch gate + `execve`/`execveat` → `ERRNO|EPERM` rules) plus a functional run of the `system("/bin/sh")` hijack inside the container: no shell, EPERM.
2. `exploit.py` against the container (`python exploit.py <host>:<port>`): 10/10 with ASLR.
3. Gadget/offset table above re-derived from the image's `libc.so.6` (pwntools `ROP`) — CI-checkable in one command.
4. `nm`/`strings` on the handout binary: no `print_flag_report`, no `/app/flag.txt`, no `exec*`/`system`.

## Sources / Prior Art

- SROP (sigreturn-oriented programming, `rt_sigreturn` + `pop rax`): standard seccomp-ORW CTF pattern.
- `pwnlemetry` (2025) / `ADR-0001`: the poisoning chain kept verbatim as moves 1–3.

## References / More Information

- [`ADR-0001`](./0001-cellar-ledger-archived-record-uaf-tcache-poisoning.md): moves 1–3, record-alignment rules, note I/O contract — all still in force.
- [`ADR-0002`](./0002-binary-handout-build-time-flag.md): flag mechanics unchanged; handout contents amended by this ADR.
- ADR-0004 (not yet written, parked): decoy attack surface — renumbered from "ADR-0003" since this decision took the number.
