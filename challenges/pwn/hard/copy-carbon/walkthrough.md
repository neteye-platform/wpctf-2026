# Copy Carbon — walkthrough

**Category:** pwn · **Difficulty:** hard
**Flag:** `WPCTF{c0py_0n_wr1t3_r3fc0unt_us3_4ft3r_fr33}`

## Handout

- `copy_carbon` — the service (x86-64, stripped)
- `copy_carbon.c` — its source
- `libc.so.6`, `ld-linux-x86-64.so.2` — the exact runtime (Ubuntu GLIBC 2.39-0ubuntu8.9)
- `Dockerfile` — how it is served (socat, non-root, seccomp)

Mitigations: PIE, NX, stack canary, Full RELRO, ASLR. A seccomp filter kills
`execve`/`execveat`/`fork`/`clone`, so no shell — the flag file must be read
with an `open`/`read`/`write` chain. There is no flag-printing function.

## The service

A "current dataset" of `NSLOT` block slots. Each `block_t` (0x48 bytes, a 0x50
chunk) is reference counted:

```c
struct block { long refcount; long len; char *content; long cap; char name[0x28]; };
```

Commands: `new`, `set/edit` (allocates a content buffer, copy-on-write when a
block is shared), `show` (dumps `cap` bytes of `content`), `snapshot` (saves the
slots and bumps each refcount), `rollback`, `release`.

## The bug (refcount UAF in rollback)

`rollback` restores the popped snapshot's block pointers into the current
dataset (ownership transfer) and releases the previously-current blocks — that
part is correct. The mistake is a **second** release of the very same restored
blocks, as if the popped snapshot still owned them:

```c
for (k) { old = cur[k]; cur[k] = v->snap[k]; block_unref(old); }  /* ok */
for (k) block_unref(v->snap[k]);   /* BUG: cur[k] still points here */
```

`snapshot()` then `rollback()` drives a block whose only remaining owner is the
current dataset to refcount 0 and frees it, leaving `cur[k]` dangling — a
use-after-free.

## Exploit (deterministic; single size classes ⇒ LIFO tcache)

**1 — heap leak.** Trigger with `slot0 = A` (content `Ac`, a 0x110 chunk in its
own bin) and `slot1 = spare` (0x50, no content). After `snapshot`+`rollback`,
`A` and `spare` are freed while `cur[0]=A`, `cur[1]=spare` dangle. `Ac` is the
sole entry of the 0x110 tcache bin, so its safe-linked `next` is
`PROTECT_PTR(&Ac, NULL) = &Ac >> 12`. `show(0)` dumps `Ac`, and
`heap_base = (Ac[0:8] << 12) - 0x2000`.

**2 — arbitrary read/write.** The 0x50 bin holds `[spare, A]`. `new(2)` takes
`spare` as a struct; the next 0x50 allocation (the content buffer of block 2)
lands on `A`. Writing that buffer forges `A`'s `{len, content, cap}` as seen
through the dangling `cur[0]`:

- `show(0)` → dump `cap` bytes from `content` = **arbitrary read**
- `set(0)` (refcount forged to 1 ⇒ no COW) → write to `content` = **arbitrary write**

**3 — libc leak.** Allocate a 0x500 content (a 0x510 chunk, above the tcache
limit) plus a guard block so it is not adjacent to the top chunk, then release
it: it lands in the unsorted bin with `fd = main_arena`. A bounded heap read
locates the `0x511` header; `libc_base = fd - 0x204b20`.

**4 — stack leak.** Arbitrary-read libc `environ` → a stack address, then scan a
window for the qword equal to `libc_base + 0x2a1ca` (the return into
`__libc_start_call_main`) = **main's saved return address**.

**5 — ORW ROP.** Arbitrary-write a chain over main's saved RIP (the canary sits
below it and is untouched):

```
open("/reports/maintenance_report.txt", 0)   ; fd = 3 (0,1,2 are the socket)
read(3, buf, 0x80)
write(1, buf, 0x80)
```

built from `pop rdi`, `pop rsi`, and
`pop rdx ; xor eax,eax ; pop rbx ; pop r12 ; pop r13 ; pop rbp ; ret`
(`libc+0xb513c`). Sending `0` makes `main` return into the chain and the flag is
written to the socket.

`exploit.py` runs the whole thing against the local binary or a remote instance
using only the public handout. It is reliable (tested 6/6 over TCP).

```
./exploit.py            # local ./copy_carbon
./exploit.py HOST PORT  # remote
```

## Why the anti-goals hold

No memory read reveals the flag (it is only in a file), and no shell is possible
(seccomp), so a syscall chain is required — the "hard" comes from reconstructing
the shared-ownership lifecycle and composing the primitives, not from guessing
server internals or winning a race.

## Rebuilding (organizers)

```
./build.sh   # image wpctf2026-challenges:copy-carbon + copy-carbon.zip handout
```

The hardcoded offsets in `exploit.py` (`0x204b20` main_arena unsorted fd,
`0x2a1ca` main return, `0xb513c` rdx gadget, `0x2000` heap delta) are tied to
the pinned libc `2.39-0ubuntu8.9`; if the base image glibc changes, refresh them
from the shipped `libc.so.6`.
