# CellarKeeper — Walkthrough

> Prerequisites: tcache basics + glibc's safe-linking. Canonical reading:
> shellphish/how2heap `tcache_poisoning.c` and the glibc 2.32 safe-linking
> commit (`a1a486d7`). This walkthrough mirrors
> [`docs/design-notes.md`](docs/design-notes.md) move by move.

## Recon

```
$ checksec cellarkeeper
Partial RELRO, canary, NX, no PIE, not stripped
$ nm cellarkeeper | grep casks
00000000004040c0 b casks
```

`struct cask` is 64 bytes, reconstructed from `nm` sizes and disassembly:
`label[40] @ +0x00`, `note_len @ +0x28`, `note* @ +0x30`, `_pad @ +0x38`.
`casks[8]` sits in `.bss` at `0x4040c0` — no PIE, so fixed; `aligned(16)`,
so every record is a valid tcache landing. Partial RELRO keeps the GOT
writable with lazy binding on: the door ADR-0003 left open (Move 4).

The bug lives in `retire`: it `free`s `casks[i].note` and clears only
`in_use`. Because `view`/`edit` gate on `note != NULL` rather than `in_use`,
archived records stay readable and writable through a dangling pointer —
classic UAF. Every note is `malloc(0x68)`: one size class, one tcache bin.

Fire up pwndbg:

```
$ gdb -q ./cellarkeeper
gef> break *main+<after first menu>   # or just run and break at retire
```

## Move 1 — leak the heap through the mangled `next`

`add` slots 0 and 1 with **8-byte** notes, then `retire` 0 followed by 1.
The two `0x70` chunks drop into the one tcache bin, LIFO: slot 1, freed last,
is the head; slot 0 the tail. `view` slot 0 dumps raw bytes, and the tail's
safe-linked `next` — mangled `NULL` — leaks as a first qword of
`L = chunk >> 12`.

In pwndbg, after the retires (`heap` / `vis`):

```
chunk0 (tail)  next = 0x0000000002c5cc      ← mangled NULL = chunk0 >> 12
chunk1 (head)  next = chunk0 ^ (chunk1 >> 12)
```

`L` doubles as the safe-linking key for **both** chunks: the tcache struct
and the two `0x70` chunks live inside the heap's first 4 KiB page, so `>> 12`
collapses them: `chunk0 >> 12 == chunk1 >> 12`. No second leak, no heap-base
reconstruction — the poison target is a static `.bss` address anyway.

> Two frees are load-bearing on glibc 2.39: `__libc_malloc` pops the tcache
> only while `counts[idx] > 0`. One free buys exactly one pop, and a poison
> behind it never gets reached — the second `malloc` falls through to the top
> chunk. Two frees set count = 2, so poisoning the head leaves both consuming
> allocations inside the bin.

## Move 2 — forge the freelist pointer

`edit` slot 1 writes through the bin **head**'s dangling pointer, replacing
its first qword with a mangled pointer to the ledger table itself:

```
forge = p64(L ^ 0x404100)  # 0x404100 = &casks[1]
```

`vis` now shows the tcache bin pointing into `.bss`. tcache stores and
returns the user pointer with **no size check on pop**, so `0x404100` is
exactly what `malloc` hands back — no fake chunk header, no `-16` offset.

## Move 3 — consume two allocations

- `add` slot 2 → pops the real head chunk (count 2 → 1; bin head is now the forged entry).
- `add` slot 3 → pops the forged entry (count 1 → 0). Confirm in pwndbg:

```
(gef) p/x casks[3].note
$1 = 0x404100          # slot 3's "note buffer" IS cask 1's record
```

(The bin's next entry is now garbage read from `casks[1]`'s label bytes —
irrelevant; the exploit never allocates again.)

## Move 4 — name libc (lazy binding pays off)

`edit` slot 3 rewrites `casks[1]`'s record wholesale: that record's `note`
pointer is now a write-what-where primitive aimed at `view`'s raw dump. Point
`note` at `free@GOT` (`0x404000`), set `note_len = 8`, and `view` slot 1:

```
record  = b"reserve".ljust(40, b"\0")
record += p64(8)                      # note_len
record += p64(0x404000)               # note = &free@GOT
record += p64(0)                      # _pad
```

The first `retire` already resolved `free@plt`, so the GOT slot holds a live
libc address — lazy binding plus partial RELRO, exactly ADR-0003's point:
`libc_base = leak - 0xade30` (`free` in the shipped libc).

## Move 5 — find the menu loop's return slot

The same view trick on `note = libc + 0x20bd58` (`environ`) yields a stack
pointer near the top of the server's stack. The slot you want is the return
address of every call made from main's menu loop: `main`'s rsp is constant
inside the loop (`push rbp; sub rsp,0x10`), so `read_long`, `cmd_edit`, and
`exit` all push their return address to the SAME slot L. The `environ − L`
delta, though, is NOT constant — socat injects per-connection env vars
(`SOCAT_PID`, ports) that shift main's frame by kilobytes.

Use a frame invariant instead. Disassembly gives main's frame around L:

| addr | contents |
|---|---|
| L | return address (the slot every menu call's `ret` pops) |
| L+8 | main's `choice` local (rewritten by `read_long` every iteration) |
| L+0x10 | stack canary |
| L+0x18 | saved rbp |
| L+0x20 | return into `__libc_start_call_main` = `libc_base + 0x2a1ca` |

Scan downward from `environ` in 0x68-byte raw reads until the qword
`p64(libc_base + 0x2a1ca)` appears; then `retslot = hit − 0x20`. Recomputed
per connection — no baked delta.

## Move 6 — place a sigreturn ORW chain

`main` installs seccomp before the menu: `PR_SET_NO_NEW_PRIVS` plus a BPF
filter returning `EPERM` for `execve`/`execveat`. No shell, no `system`, no
one-gadget — the flag at `/app/flag.txt` can only be
**open/read/write**'d. The shipped libc has `pop rdi` (`+0x10c08d`),
`pop rax` (`+0xdd337`), `syscall;ret` (`+0x99096`), `ret` (`+0x28a92`), but
no `pop rdx`, so plain ROP can't set the third syscall argument.
`rt_sigreturn` stays allowed, so a sigreturn frame becomes a register
setter: each stage is a `pop rax(15); syscall` stub followed by a 0xf8-byte
`SigreturnFrame` (`rip` = syscall gadget, `rsp` = next stage's stub start,
`fpstate` NULL — kernel accepts that, just resets FP state). Four stages:

```
open(0x4041c0, 0, 0)        # casks[4].label holds "/app/flag.txt" (via add)
read(3, 0x404140, 0x40)     # fd 3: only 0/1/2 are open; buffer = casks[2].label
write(1, 0x404140, 0x40)
exit(0)
```

One layout gotcha: `L+8` is main's `choice` local, and `read_long` rewrites
it with `3` right before the trigger fires. So stage 0 opens with `pop rdi`
to eat that 3, then `pop rax(15); syscall`; frame 0 sits at `L+40`.

## Move 7 — arm the GOT, fire

Write libc's `ret` gadget to `exit@GOT` (`0x404078`) and every later
`exit(0)` — option 6 or stdin EOF — becomes a no-op. Now place the chain's
first qword with the FINAL edit, so nothing touches `L` after it: `read_raw`
runs after that call's `read_long`, and `cmd_edit`'s own `ret` pops `L`
straight into the chain. `open` returns 3, the flag lands in
`casks[2].label`, `write` dumps it to the socket:

```
WPCTF{...}
```

The scripted version lives at [`exploit.py`](exploit.py) in the challenge
root: `python exploit.py <host>:<port>`.

## Notes

- Self-targeting also works: `add` slot C with a full 64-byte record aimed
  at C's own slot — `add`'s field-write order puts `read` after the
  bookkeeping, and the crafted bytes define the whole record anyway.
- Retiring a slot whose note points into `.bss` prints
  `free(): invalid pointer`; a third allocation after the poison pops
  garbage with `malloc(): unaligned tcache chunk detected`. Both crashes
  teach the model; the win needs neither.
- The win names libc gadgets, so `libc.so.6` and `ld-linux-x86-64.so.2` ship
  in the handout — run the local copy under the shipped loader
  (`./ld-linux-x86-64.so.2 --library-path . ./cellarkeeper`) so gadget
  offsets match the server exactly.
- A `system("/bin/sh")`-style hijack of `exit@GOT` goes nowhere: `execve`
  returns `EPERM` and the process dies. That is the whole point of the
  seccomp filter — the win must be a plain read.

