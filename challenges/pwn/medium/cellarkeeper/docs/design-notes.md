# CellarKeeper — Design Notes

Companion to [`ADR-0001`](./adr/0001-cellar-ledger-archived-record-uaf-tcache-poisoning.md)
and [`ADR-0003`](./adr/0003-remove-render-got-hijack-seccomp-forced-orw.md):
the ADRs record *what* was decided and *why*; these notes walk through the decided
design in full detail — the app, the memory model, the defect, and the intended
chain move by move. The walkthrough will mirror these steps at pwndbg level.

## The one-paragraph version

A winery's cellar ledger binary manages up to 8 cask records. Each record has a
label (inline) and a tasting note (a heap chunk, always `malloc(0x68)`). When you
"retire" a cask, the note is `free`'d but the record keeps its pointer — the
archive stays browsable and even editable. That one dangling pointer, on top of
modern glibc's tcache + safe-linking, is the whole challenge: leak the heap from a
freed chunk's mangled metadata, forge a freelist pointer, make `malloc` hand you
the ledger's **own static table**, repoint a record's `note` to turn `view` into
an arbitrary-address read, leak libc through the lazily-bound `free@GOT`, hijack
`exit@GOT`, and fire a sigreturn chain that open/read/write's `/app/flag.txt`.
`execve`/`execveat` return `EPERM` under the binary's seccomp filter, so the
flag can only be *read* — never exec'd out by a shell (ADR-0003).

## The player experience

Players get `README.md`, `cellarkeeper`, `libc.so.6`, `ld-linux-x86-64.so.2`.
Running it (or `nc` to the service) gives:

```
1. add cask        → pick slot 0-7, label ≤39 bytes, tasting note ≤0x68 bytes
2. view cask       → prints label + raw note bytes (note_len bytes, write() — NUL-safe)
3. edit note       → rewrite a slot's tasting note
4. retire cask     → marks archived, frees the note chunk
5. list ledger     → slot status table (active/archived/empty)
6. exit
```

Everything else in the binary is deliberately boring: hardened integer parsing,
bounded copies, `puts`-style fixed prompts (no user data reaches a format string).
The binary is not stripped, PIE off, canary on — and deliberately **partial**
RELRO with lazy binding: the writable GOT is the intended door, not an oversight
(ADR-0003).

## Data model

```c
struct cask {                 // 64 bytes, aligned(16)
    char     label[40];       // +0x00
    uint64_t note_len;        // +0x28
    char    *note;            // +0x30   ← malloc(0x68), always; the repoint target
    uint64_t _pad;            // +0x38   (ADR-0003 removed the render fnptr)
};
static struct cask casks[8] __attribute__((aligned(16)));   // .bss, fixed address (no PIE)
static uint8_t     in_use[8];
```

Two structural choices carry the whole design:

- **The table is in `.bss`, not the heap.** With PIE off, `&casks[i]` is visible in
  the handout with `nm`, so the poison target needs no leak. The libc addresses
  the win later names come from the binary itself: pointing a record's `note`
  at `free@GOT` and viewing it dumps a resolved libc pointer (lazy binding,
  writable GOT — ADR-0003).
- **Every note allocation is `malloc(0x68)`** regardless of content length. One
  size → exactly one tcache bin → the exploit is four moves, not feng shui.
  `note_len` only records how many bytes are actually stored/displayed.

## The defect, told as fiction

"Archived vintages stay in the ledger — browse them, even amend the notes years
later." Implementation:

```c
void retire(int i) {
    if (!in_use[i]) { puts("slot is empty"); return; }
    free(casks[i].note);
    in_use[i] = 0;        // ← the ONLY field cleaned
}                         // note, label, note_len all survive
```

`view`/`edit` gate on `casks[i].note != NULL`, not on `in_use` — so both happily
use the freed pointer. This is realistic partial-state-cleanup, the same bug family
as 2025's `delete` that forgot `chunks[i] = NULL`, just dressed as a product
feature.

## 30-second allocator background (what the player must learn)

`free` of a small chunk puts it in the thread cache: a per-size **singly-linked
LIFO list**. A freed chunk's *first 8 user bytes* become `next` — the list pointer
lives inside the free chunk itself. `malloc` of that size pops the head.

Since glibc 2.32 that pointer is **mangled** ("safe-linking"): what's actually
stored in the chunk is

```
stored = next ^ (address_of_the_chunk >> 12)
```

so to fake a `next`, you must know the freed chunk's own address → you must first
leak a heap address → the leak and the forge are two halves of one lesson. That
XOR is the "new mechanic" of this challenge — nothing else in the chain is exotic.

## The intended chain, move by move

**Move 1 — leak the heap.** `add` slots 0 and 1 (any short note), then `retire` 0
*then* `retire` 1. Both freed `0x70` chunks are now in the one bin (count = 2);
because they are the first two heap allocations they sit in the same 4 KiB page as
the tcache bookkeeping, so they **share one safe-linking key** `L = addr >> 12`.
The bin is a LIFO, so after retiring 0 then 1 the head is chunk 1 and the tail is
chunk 0, whose `next` is NULL-mangled. `view` slot **0** (the tail) dumps raw
bytes (the `write()`-based display exists *precisely* so this leaks): its first
qword reads `0 ^ (addr >> 12) = L`. That is all you need — `L` is exactly the
mangling key for both chunks, the low 12 bits the shift drops are irrelevant, and
the poison target is a static `.bss` address, so there is no heap base to
reconstruct and no second leak.

> **Why two frees, not one (this is load-bearing on the pinned glibc 2.39).**
> `__libc_malloc` pops the tcache only while `tcache->counts[idx] > 0`. With a
> single freed chunk the first `malloc` drives the count to 0, so the *second*
> `malloc` skips the tcache entirely and the forged `next` is never consumed —
> the allocation falls through to the top chunk and the chain dies. Freeing two
> chunks starts the count at 2, so both consuming allocations in Move 3 pop from
> the tcache. (A single free happens to work on glibc ≥ 2.40, where that gate was
> reworked; we target the server's 2.39, and two frees are correct on every
> glibc ≥ 2.32.)

```
tcache bin 0x70:  HEAD chunk1  →  mangled(chunk0)
                  TAIL chunk0  →  mangled(NULL) = L = chunk0 >> 12   ← view slot 0 leaks this
```

**Move 2 — forge.** `edit` slot **1** writes through the dangling pointer of the
bin *head* (chunk 1, retired last), overwriting its `next` field:

```c
edit(1, p64( &casks[1] ^ L ))     # L is chunk1's key too (same page as chunk0)
```

When malloc unmangles this on pop it computes `L ^ (&casks[1] ^ L) = &casks[1]`,
so it believes the next free chunk sits exactly at `&casks[1]`.

```
tcache bin 0x70:  HEAD chunk1 → &casks[1]      # "there's free memory in the ledger table"
```

(`aligned(16)` on the table + 64-byte stride ⇒ every `&casks[i]` is 16-aligned,
which is all tcache checks on pop. tcache stores and returns the mem/user
pointer and reads no size field, so the forged `next` is exactly the address
`malloc` returns — no `-16` chunk-header offset is needed or wanted.)

**Move 3 — consume two allocations.** Each `add` is a `malloc(0x68)`, and the bin
is a LIFO that returns what's forged:

- `add` slot 2 → pops the real head chunk 1 (count 2 → 1). One poison consumed.
- `add` slot 3 → pops the forged entry (count 1 → 0, still `> 0` at entry so the
  pop happens). **`malloc` returns `&casks[1]`** — slot 3's "note buffer" *is*
  cask 1's record. The tcache now nominally continues at whatever bytes sit at
  `&casks[1]`'s first qword; the exploit never allocates again, so it's irrelevant.

**Move 4 — leak libc through the GOT.** `edit` slot 3 (whose note overlaps
`casks[1]`) rewrites cask 1's record: `note = &free@GOT`, `note_len = 8`.
`view` slot 1 dumps the 8 raw bytes — a resolved libc address, because the
first `retire` forced lazy binding to fill that slot and Partial RELRO left
it writable (ADR-0003). Subtract `free`'s offset → libc base.

**Move 5 — find the return slot.** Same view trick on libc's `environ` gives
a stack pointer. `environ − slot` is **not constant** (socat injects
per-connection `SOCAT_PID`/port env vars that shift main's frame), so the
reference exploit scans down from `environ` for the qword
`libc_base + 0x2a1ca` — the `__libc_start_call_main` return address that
main's frame keeps at a constant +0x20 above the slot every menu-loop call
pushes to (`main`'s rsp is fixed inside the loop, so `read_long` /
`cmd_edit` / `exit` share the slot).

**Move 6 — sigreturn ORW chain.** Seccomp (`execve`/`execveat` → `EPERM`)
kills every shell/one-gadget path, and the libc has no `pop rdx`, so plain
ROP can't fill the third syscall arg: each stage is a `pop rax(15); syscall`
stub plus a full sigreturn frame (frame rsp = next stub start; NULL fpstate
is accepted). open(`/app/flag.txt`) → read(fd 3) → write(1) → exit. Stage 0
starts with a spare `pop rdi` because slot+8 is main's `choice` local,
rewritten by `read_long` immediately before the trigger.

**Move 7 — arm and fire.** `exit@GOT` := libc `ret` (every later `exit(0)`
is a no-op). The chain's first qword goes in LAST: `read_raw` runs after
that `edit`'s own `read_long`, so `cmd_edit`'s return pops it straight into
the chain. open/read/write dump `/app/flag.txt` to stdout: flag.

```mermaid
flowchart TD
    A["add 0 and 1, retire 0 then 1: two chunks enter tcache, count = 2"] --> B["view 0 (tail): leak L = chunk0 >> 12 from mangled NULL-next"]
    B --> C["edit 1 (head): next := &casks[1] ^ L"]
    C --> D["add 2: pops the real head chunk"]
    D --> E["add 3: pops the forged entry, slot 3 note IS casks[1]"]
    E --> F["note := free@GOT / environ: libc + stack leaks"]
    F --> G["scan for libc return qword -> return slot; place SROP chain; exit@GOT := ret; final write fires ORW"]
```

## Why each "boring" choice closes a side door

| Door | Status / how it's fenced |
|---|---|
| GOT overwrite | **open by design** (ADR-0003): partial RELRO + lazy binding. `free@GOT` is the libc leak, `exit@GOT` the firing slot |
| Get a shell | no `system`/`exec*` PLT entries in the binary; and *any* libc route (system, one-gadget, `execve` frame) dies because seccomp returns `EPERM` for `execve`/`execveat` — forced ORW |
| Libc leak → ROP | intended act-2 (libc ships in the handout). No heap route exists (fixed 0x68 frees never reach unsorted bin); the leak is `free@GOT` via the tcache-earned arbitrary read. Payoff capped by seccomp + no `pop rdx` in libc → sigreturn frames, ORW only |
| Arbitrary read | after the poison, `note` points anywhere and `view` dumps ≤ 0x68 bytes — that IS the intended leak primitive |
| Overflow | label copies bounded; note content ≤ allocation size by construction |
| Stack shenanigans | reachable only through the GOT hijack; seccomp caps the payoff at read-the-flag |
| Format string | no user data ever reaches a `printf`-family function |

The net effect: **every road still starts in the tcache** — the GOT door (ADR-0003)
only opens *after* the poisoning works, and its payoff is fenced by seccomp. The
pedagogy can't be sidestepped, and failing at it produces crashes with glibc's
self-explanatory error messages (a mis-aligned forge prints
`malloc(): unaligned tcache chunk detected` — a free hint).

## What makes it ⭐⭐⭐ for this cohort

Versus 2025's medium, skills transfer directly: reconstruct a struct from a
not-stripped binary, find the one defect. New skills, all from ADR-0003's chain:
turning a dangling pointer into a *chosen-address allocation* through mangled
tcache pointers; reading libc out of a lazily-bound GOT slot; firing a
sigreturn-based ORW chain when seccomp forbids execve and the libc has no
`pop rdx`. Still removed by design (multiple bins, consolidation, FSOP,
one_gadgets): the fixed size class is precisely the difficulty budget. The
self-inflicted failures are all *educational* (retire the corrupted slot →
`_int_free` on a non-heap pointer; allocate a third time → garbage pop), so the
failure modes teach the model rather than punish with silence.

## Known sharp edges for implementation

- The order of field writes inside `add`/`edit` decides whether self-targeting
  (`i == C`) also works; the documented chain (add into one slot, own another)
  must work regardless — the exploit test pins it.
- `view` on a slot whose `note_len` survived but whose chunk was reallocated
  prints live-ish bytes — fine, it's all within the one chunk size, no UB beyond
  what UAF already is.
- The forged pop makes tcache's next-entry garbage: acceptable because the win
  needs no allocation after; the walkthrough should call this out so solvers
  don't panic.
- `environ` sits a **per-connection** distance from main's frame (socat env
  vars), so any exploit baking a fixed `environ − retslot` delta breaks on
  the served path. The reference exploit scans for the `__libc_start_call_main`
  return qword at `retslot + 0x20` instead.
- All calls from main's menu loop share one return-address slot (main's rsp
  is constant in the loop): whatever the final chain write lands there, the
  *edit itself* pops it — the chain fires on `cmd_edit`'s return, one step
  before option 6 could ever trigger `exit@GOT`.
