# ADR-0001: Cellar ledger with archived-record UAF as the path to tcache poisoning

- **Status:** Accepted, **partially superseded by [`ADR-0003`](./0003-remove-render-got-hijack-seccomp-forced-orw.md)** (move 4 win mechanic, `-z now`/full-RELRO, no-libc property; moves 1–3, record layout, and note I/O contract remain in force)
- **Date:** 2026-10-16
- **Deciders:** marco-zan
- **Component:** `cellarkeeper` — cellar ledger binary (the whole challenge surface)
- **Impact:** Challenge-wide (binary, handout, exploit, walkthrough)

## TL;DR

> In the context of this edition's medium pwn, we considered a calloc-only ledger (tcache bypass trivia), a `scanf` width-mismatch size corruption, a double-free consolidation puzzle, and a negative-index table overflow. Because last year's medium already rewarded reconstructing a struct and retargeting its function pointer to a data-printing function — and the delta we want players to learn this year is exactly one modern allocator mechanic — we chose a wine-cellar ledger whose "archived" records keep their note pointer after free (a plain UAF), with the win reached by leaking the heap through a freed chunk's safe-linked pointer, poisoning the tcache freelist to land a new allocation on the ledger's own static table, and retargeting the record's render callback to `print_flag_report`. Accepted downside: solvers must learn tcache freelist mechanics and safe-linking pointer mangling from public material; no hint toward either appears in our fiction.

## Context

The 2025 medium (`pwnlemetry`, ⭐⭐⭐) asked for two muscles: static reconstruction of a heap struct from raw offsets, and a one-write exploit — an unchecked read into `hostname[64]` overflowing into the adjacent function pointer, retargeted to a signature-compatible `read_admin_token`. No leak, no `free`, no allocator internals were touched. Its build house style is `-no-pie -fstack-protector-all -O0 -Wl,-z,now -Wl,-z,relro`, not stripped, ubuntu:24.04 runtime.

Fixed constraints for the 2026 medium, per the owner:

- **Exactly one new mechanic** relative to 2025: getting the write, not spending it. Last year the overflow was handed to the player by the buggy read; this year the player must *earn* the write through the allocator.
- Win is **data exfiltration, not a shell** (house style; also deletes the ROP/shellcraft branch entirely).
- The defect must be **simple to state once found** ("archived records keep their pointer"); difficulty lives in the exploitation chain, not in bug hunting.
- The intended chain **never touches libc symbols**, so the handout ships no `libc.so.6` and the solve is identical on the player's local glibc (≥ 2.32) and on the server's pinned 2.39. This is a deliberate property, see Drivers. *(Superseded by ADR-0003: removing `render` makes the win libc-dependent; handout ships `libc.so.6` + `ld.so`.)*
- Fiction is strict: the README sells a product; it contains no technical hints.
- The binary is the only artifact shipped to players (2025 convention).

## System Context / Component Relationships

**Boundary:** the `cellarkeeper` binary — its menu loop, cask-record table, note allocation lifecycle, and the render-callback dispatch. The container topology, flag delivery, and player packaging are outside this decision (see [`ADR-0002`](./0002-binary-handout-build-time-flag.md)).

| Other component or boundary | Relationship to scoped component | Interface and direction of data, control, or trust |
|---|---|---|
| Solver (player) | Upstream, untrusted | stdin/stdout TCP session with the menu; also static analysis of the shipped binary (not stripped, PIE off) |
| glibc malloc/free (2.39, pinned) | Scope depends on it | `binary → allocator`: `malloc(0x68)` per note, `free` on retire; tcache + safe-linking semantics are load-bearing for the intended chain |
| Cask record table (`casks[8]`, `.bss`, 16-byte aligned) | In scope | fixed addresses; each record holds `label`, `note_len`, `note*`, `render*` — the table is the intended poisoning target and holds the overwrite point |
| `print_flag_report` (in-scope function) | In scope | reads `/app/flag.txt` at call time via `open`/`read`/`write`; never linked to `exec*`/`system`; reachable only through a `render` slot |
| Flag file `/app/flag.txt` | Depends on scope | `chal`-owned, mode `0400`; the file is produced by the build harness per [`ADR-0002`](./0002-binary-handout-build-time-flag.md) |

## Decision Drivers

1. One new mechanic versus 2025 — safe-linked tcache poisoning — with the 2025 win grammar (callback retargeting) kept intact as the payoff.
2. Zero libc coupling in the intended solve: no libc leak, no libc offsets, no shipped `libc.so.6`, no local/remote glibc-version trap.
3. Determinism: a **single tcache size class** for all note allocations makes the poison arithmetic positional — two freed chunks (count ≥ 2, so the pinned glibc 2.39 still pops the forged entry on the *second* allocation), one mangled pointer forged on the bin head, two consuming allocations — with no bin juggling or feng shui.
4. The defect must read as realistic sloppiness (partial state cleanup on "archive"), not as a caricature; the view/edit of archived records is a plausible product feature whose only crime is keeping the pointer.
5. Unintended exits closed by construction: Full RELRO (no GOT), no PIE needed by us but the target is `.bss` (static), no `exec*`/`system` in the binary (no shell even with arbitrary call), no user-controlled format string, view writes bounded by the record's stored `note_len ≤ 0x68` (no arbitrary read).
6. Returning players should feel continuity with `pwnlemetry`: a struct with a function pointer, a signature-compatible printer, and a token-shaped win.

## Decision

**We will build `cellarkeeper`, a wine-cellar ledger binary whose archived records remain viewable and editable while `free`-ing their note on retire (UAF), with the intended solve: heap leak from a freed note → safe-link pointer forge → tcache poison onto the `casks` table → `render` retarget to `print_flag_report`.**

- **Application surface.** Menu over stdin/stdout: `1 add cask` (slot 0–7, label ≤ 39 bytes, tasting note ≤ 0x68), `2 view`, `3 edit note`, `4 retire`, `5 list`, `6 exit`. Unbuffered stdio; numeric parsing hardened (`fgets` + `strtol`), one vulnerability only.
- **Record layout** (`.bss`, `static struct cask casks[8] __attribute__((aligned(16)))`, 64 bytes each: `char label[40]`, `uint64_t note_len`, `char *note`, `void (*render)(const struct cask *)`). Aligned(16) + 64-byte stride makes every record address a legal 16-aligned tcache target; the returned user pointer will sit exactly on a record.
- **Allocation rule (the determinism lever).** Every note allocation is `malloc(0x68)` regardless of content length, so **all** note chunks share one tcache bin; `note_len` records only the stored bytes.
- **Note I/O contract (counted raw bytes — this is what makes the UAF usable).** `label` is read with `fgets` into `label[40]` (newline stripped, NUL-terminated). Note *content* is never read as a string: `add` and `edit` both prompt for a length `n` (`fgets` + `strtol`, `1 ≤ n ≤ 0x68`), set `note_len = n`, and read exactly `n` raw bytes into the note buffer with a full `read(2)` loop — so NUL bytes and embedded pointers are stored verbatim. `view` emits `write(1, note, note_len)`. The leak (NUL-safe raw output) and the forge (writing a NUL-containing pointer, then a full 64-byte record onto `&casks[i]`) both depend on this; a `scanf`/`%s`/`fgets`-string note would stop at the first NUL or newline and break the intended chain.
- **The defect.** `retire` marks the slot `in_use = 0`, calls `free(casks[i].note)` — and keeps `note`, `label`, `note_len`, `render`. Fiction: archived vintages stay in the ledger ("you can still browse the archive"). Consequences: `view` on an archived slot prints raw note bytes (a write of `note_len` bytes, NUL-friendly → leaks allocator metadata); `edit` on an archived slot writes through the dangling pointer (the write primitive). `add` on an archived slot reuses it: fresh `malloc`, new pointer — old chunk stays in the bin, harmless.
- **Intended chain, four moves.**
  1. **Heap leak.** Add A and B, `retire` A *then* B, so the one `0x70` bin holds two chunks (count = 2) that share one safe-linking key (both are in the heap's first page). The tail (A) has a NULL-mangled `next`, so `view` A reads back `L = note_ptr_A >> 12` — exactly the mangling key for both chunks; the low 12 bits the shift drops are never needed, and the target is a static `.bss` address, so no heap-base reconstruction and no second leak are required.
  2. **Forge.** Write via `edit` B (the bin head) `p64(L ^ &casks[i])` over its dangling `next`. tcache stores and returns the mem/user pointer and does **no size check on pop**, so the forged `next` is the address `malloc` hands back directly — no chunk-header offset (an earlier draft wrote `&casks[i] - 16`, a fastbin-attack reflex; tcache needs no fake header, and the `-16` would land the note 16 bytes short of the record).
  3. **Consume twice.** `add` pops the real head chunk B (count 2 → 1); `add` again (slot C) pops the forged entry (count 1 → 0) → C's `note` points at `&casks[i]` for any chosen `i`. **Two frees are required:** glibc 2.39 gates the tcache pop on `counts[idx] > 0`, so a single-free poison would make the second `malloc` skip the tcache and fall through to the top chunk (a single free works only on glibc ≥ 2.40; two frees are correct on every glibc ≥ 2.32, including the pinned 2.39).
  4. **Retarget & win.** *(Superseded by ADR-0003: `render` and `print_flag_report` are deleted; the win becomes `exit@GOT` hijack + seccomp-forced ORW.)* `edit` C overwrites the record it now overlaps: because `C.note == &casks[i]`, the 64 bytes written land on `casks[i]` — keep sane fields, set `render = &print_flag_report` (static address, visible in the not-stripped handout). Then `view` slot **i** dispatches the record just written: `casks[i].render(&casks[i])`; the `print_flag_report(void)`-shaped callee ignores its argument (SysV, `rdi` — same grammar as `read_admin_token`) and emits `/app/flag.txt`. (Choosing `i == C`'s own slot also works — then edit and trigger are the same slot — but the documented chain keeps them distinct.)
- **`print_flag_report` contract.** `open("/app/flag.txt", O_RDONLY)` → `read` ≤ 256 → `write` to stdout → `close`; on `open` failure prints a cellar-flavored error. The flag exists only inside `/app/flag.txt` at runtime: not in `.rodata`, not in the handout, greppable by `strings` to nothing.
- **Build identity (2025 house style, copied).** `gcc -Wall -no-pie -fstack-protector-all -O0 -Wl,-z,now -Wl,-z,relro` *(ADR-0003 drops `-z now` for partial RELRO so the GOT stays writable)*, not stripped, built in a digest-pinned `ubuntu:24.04` stage so server-side glibc is exactly 2.39; the solver's local glibc ≥ 2.32 runs the same exploit because the chain references only binary-static addresses and heap-relative math.
- **Hygiene.** Exactly one planted defect. No `execve`/`system`/`popen`, no `printf(user_data)` anywhere, all numeric inputs bounds-checked, `label`/note copies size-bounded. The archive is the attack surface; everything else is deliberately boring.

## Alternatives Considered

| Option | Why it was not chosen |
|---|---|
| Calloc-only ledger (tcache never populates on alloc) | Expert allocator trivia the 2025 cohort was never asked for; as a medium it punishes missing lore rather than teaching one new mechanic |
| `scanf("%lu")` into a 4-byte field → chunk-size corruption | Excellent discovery-phase challenge, but it teaches chunk-metadata corruption instead of freelist control; kept as the backup flavor for a future edition |
| Double-free with key-field abort (botcake-style) | Measured 2025-hard territory (that slot was races and custom allocators); parked as a candidate 2026 showpiece-hard, not this |
| Negative array index to reach metadata | Good signedness pedagogy, but the target choice drags it to ⭐⭐⭐⭐ and it overlaps with reversing challenges' bug classes |
| Pin glibc 2.31 (Ubuntu 20.04) for classic raw-`fd` poisoning | Kills safe-linking — the one mechanic we chose to teach; also strands local testing on 2.40+ distros |
| PIE on, target the record table on the heap | Requires a PIE leak or self-referential gymnastics: two new mechanics where we budgeted one |

## Consequences

- **Positive:** one clearly-delimited new skill with a fully deterministic, single-bin-size solve path; zero libc-version coupling for players (no `libc.so.6` handout, no pwninit ritual); every unintended exit (GOT, shell, format string, arbitrary read) is closed by construction, so hint pressure stays low; direct narrative and mechanical continuity with `pwnlemetry`.
- **Negative / trade-offs:** players who don't know tcache/safe-linking must study external material (accepted: that is this year's lesson; public writeups and how2heap are the canonical path and we'll cite them in the walkthrough); `print_flag_report` visible in `nm` telegraphs the endgame (accepted: `read_admin_token` did the same in 2025 — the puzzle is reaching the write, not guessing the sink); `-no-pie` understates real-world hardening (house precedent); the fixed `malloc(0x68)` is synthetic (accepted: the tightness *is* the pedagogy); the UAF-via-archive is a product fiction that reviewers may find cheeky — it is plausible partial cleanup, a recurring real-world bug shape.

## Validation / How This Is Verified

1. `checksec` on the built binary equals 2025 `pwnlemetry`: Full RELRO, canary, NX, no PIE, not stripped. *(ADR-0003: Partial RELRO instead; all else unchanged.)*
2. `exploit/solve.py` (pwntools, pinned in `exploit/requirements.txt`) against the container served in podman passes **10/10** with ASLR enabled; run against the same image after the decoy-flag build to prove the flag is data, not logic.
3. `exploit/solve.py` passes on a plain host `process()` under the developer's glibc 2.43 as well as the pinned 2.39 container — the two-free chain survives both the 2.39 `counts > 0` tcache gate and its later removal, proving the solve is libc-version-agnostic and hence safe to ship the binary alone. *(ADR-0003: the win now names libc, so testing uses the shipped `libc.so.6` + `ld.so` via pwninit; the two-free poisoning core's version-agnosticism still holds for moves 1–3.)*
4. `grep -c printf` / manual audit: no format-string sink on user data; `nm` shows no `exec*`/`system`/`popen` references.
5. `walkthrough.md` reproduces the exploit by hand in pwndbg: heap leak observed at the mangled `fd`, forged pointer computed, allocation landing on `casks[i]`, retarget verified.

## Sources / Prior Art

- glibc safe-linking, commit `a1a486d7` (2.32): pointer mangling + alignment enforcement that define moves 1–2.
- shellphish/how2heap `tcache_poisoning.c` (modern variant requires the heap leak) — the canonical exercise this challenge is built to teach.
- `pwnlemetry` (WPCTF 2025, medium): struct reconstruction and signature-compatible callback retarget — the win grammar we keep.
- Securinets CTF 2025 "spell manager" (medium): same chain shape in the wild — UAF view for the safe-linked leak, poison for allocation control — validation that this is a fair medium in current CTF terms.

## References / More Information

- [`ADR-0002`](./0002-binary-handout-build-time-flag.md): player handout contents and the committed decoy flag embedded into the image.
- [`ADR-0003`](./0003-remove-render-got-hijack-seccomp-forced-orw.md): seasoned-cohort hardening — removes `render`, adds the GOT-hijack + seccomp ORW win; supersedes this ADR's move 4, build flags, and no-libc property.
- ADR-0004 (not yet written, parked by the owner): decoy attack surface — a second, fake vulnerability path to mislead late solvers; any decoy must not add a second real vulnerability to the chain decided here.
