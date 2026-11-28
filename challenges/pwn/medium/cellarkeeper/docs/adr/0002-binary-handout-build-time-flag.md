# ADR-0002: Binary-only handout with a committed decoy flag embedded into the image

- **Status:** Accepted, **amended by [`ADR-0003`](./0003-remove-render-got-hijack-seccomp-forced-orw.md)** — handout now also ships `libc.so.6` + `ld-linux-x86-64.so.2`; flag mechanics unchanged
- **Date:** 2026-10-16
- **Deciders:** marco-zan
- **Component:** Challenge build/deploy — packaging, container, flag delivery
- **Impact:** Challenge-wide (build harness, images, player drop)

## TL;DR

> In the context of shipping `cellarkeeper`, the binary reads the flag from `/app/flag.txt` at runtime (`ADR-0001`), so it is flag-independent and nothing about the flag needs to happen at build time except placing the file in the image. We considered the repo's current `--secret id=flag` bake pattern (misc challenge), a runtime `-e FLAG=...` injection (2025-style), and an earlier draft of this ADR using `build.sh [FLAG_STRING]` with a separate committed `assets/flag.decoy.txt`. We chose the simplest option the runtime-read design allows: the committed `flag.txt` at the challenge root holds a **decoy/placeholder** `WPCTF{...}` and is the single flag source; the `Dockerfile` `COPY`s it to `/app/flag.txt` (`chal:chal 0400`); the organizer overwrites `flag.txt` with the real flag out of band right before the deploy build. The handout is exactly `README.md` + the image-extracted binary; `.zipignore` keeps `flag.txt` out of the zip, and **no `libc.so.6` ships** because the intended chain never references libc symbols *(reversed by ADR-0003: the GOT-hijack win names libc, so `libc.so.6` + `ld-linux-x86-64.so.2` ship)*. Accepted downside: the committed decoy is public, and deploy-time flag rotation is a manual `flag.txt` swap + rebuild.

## Context

`ADR-0001` decided the binary reads `/app/flag.txt` at call time, so unlike quackrates (flag rendered into a served JPG) and unlike the stack-pwn convention (flag as a string constant), our artifact separation is clean: the binary is identical whether the decoy or the real flag is deployed; only the data file differs.

Constraints:

- `build_all.sh` runs every challenge's `build.sh` with **no arguments** on any organizer machine/CI — the no-argument path must be safe (decoy) and must not require secrets or network-registered flag material.
- 2025 handout convention: players receive the binary only (plus the README). The intended solve is libc-version-agnostic (validated by `ADR-0001` Validation §3), so shipping `libc.so.6` — the usual pwn handout — would leak an implementation detail ("you need allocator precision here") and buy nothing. *(Reversed by ADR-0003.)*
- The repo's misc challenge passes the flag as a docker build secret; that predates quackrates' decoy-default decision and offers no CI-safe default: every `build_all.sh` run would bake the real flag into the local image.
- The service must run unprivileged: the flag file is readable by the service user, and a solver who goes fully off-path (arbitrary code in the container) still only wins — matching the house win condition.

## System Context / Component Relationships

**Boundary:** the challenge folder's build harness (`build.sh`, `Dockerfile`, `Makefile`), the committed flag file (`flag.txt`, a decoy/placeholder), and the two produced artifacts (deployment image, player zip).

| Other component or boundary | Relationship to scoped component | Interface and direction of data, control, or trust |
|---|---|---|
| Organizer running `build.sh` | Upstream | `organizer → build`: reads the committed `flag.txt` and embeds it; the organizer swaps the real flag into `flag.txt` on the deploy machine just before building |
| `build_all.sh` (repo root) | Upstream | runs `build.sh` argument-less → always builds the committed decoy `flag.txt`, always safe |
| Build stage (`ubuntu:24.04`, digest-pinned, gcc 13) | Scope depends on it | `src/ + Makefile → binary`: house flags of `ADR-0001`; glibc exactly 2.39 in, so the binary's allocator semantics are pinned |
| Runtime stage (`ubuntu:24.04`, digest-pinned, socat) | Scope produces | per-connection `fork` + `exec` of `/app/cellarkeeper` as user `chal`; `/app/cellarkeeper` root-owned `0555`; `/app/flag.txt` chal-owned `0400` |
| Player zip | Scope produces | `README.md` + `cellarkeeper` binary extracted via `cp` from the **built image** — the binary players reverse is exactly the binary the service executes |
| Competition platform | Downstream | pulls the flag-selected deployment image; no runtime flag injection interface exists |

## Decision

**The flag is a plain file embedded in the image; the committed `flag.txt` is a decoy/placeholder swapped for the real flag at deploy time; the player handout is the README and the image-extracted binary only.**

- **Flag delivery is a plain `COPY`, not a secret.** The `Dockerfile` does `COPY flag.txt /app/flag.txt`, owned `chal:chal`, mode `0400`. No build secret (`--secret` is build-time only and never persists into the image, so it cannot serve the binary's runtime `open("/app/flag.txt")`), no `--build-arg` (lands in image history), no `-e FLAG=` (plaintext in env).
- **`flag.txt` at the challenge root is the single flag source.** It is committed with a decoy/placeholder `WPCTF{...}` value. The organizer overwrites it with the real flag on the deployment machine immediately before `build.sh` and never commits the real value. Because `build_all.sh` runs `build.sh` with no arguments, every CI/organizer-wide build bakes the committed decoy — safe by construction, with no argument or selection logic.
- **`build.sh` takes no flag argument.** It format-checks `flag.txt` (`^WPCTF\{.*\}$`), runs a plain `docker build` (no `--secret`, no build arg), extracts the compiled binary from the image via `docker cp`, and zips the handout. `.dockerignore` whitelists `flag.txt` (alongside `src/` and `Makefile`) so the `COPY` sees it.
- `Dockerfile` is a two-stage digest-pinned `ubuntu:24.04` build: stage 1 compiles via the 2025-house `Makefile` flags; stage 2 installs `socat`, creates system user `chal`, copies the binary (root `0555`) and `flag.txt` (`chal:chal 0400`), and serves `socat TCP-LISTEN:1337,fork,reuseaddr EXEC:/app/cellarkeeper` as `chal`. No `USER`-root process ever touches the flag; there is no `FLAG` env var anywhere.
- Player zip = `README.md` + `cellarkeeper` *(plus `libc.so.6` + `ld-linux-x86-64.so.2` per `ADR-0003`)*, where the binary is `cp`'d out of the built image; `.zipignore` excludes `flag.txt`, sources, docs, assets, exploit, and harness. **This exclusion is the one safety-critical control:** the deployed image is *meant* to carry the real flag, so the only places the real flag must never appear are the committed repo (hence the decoy placeholder) and the handout zip (hence the `.zipignore` line).
- **No `libc.so.6` and no `ld-linux` in the handout.** *(Superseded by ADR-0003: the win now names libc symbols and gadget offsets, so both ship, extracted from the digest-pinned image; the README's Files section lists the four files.)*

## Alternatives Considered

| Option | Why it was not chosen |
|---|---|
| `--secret id=flag` at build time (current misc template) | Wrong tool for a runtime-read flag: a BuildKit secret mount is build-time only and never lands in the image, so `/app/flag.txt` would be absent at runtime. Also no safe CI default. The secret pattern earns its keep only when the flag is *processed* at build (e.g. model generation), which does not happen here |
| `build.sh [FLAG_STRING]` + committed `assets/flag.decoy.txt` (earlier draft of this ADR) | Correct but needless machinery: a separate decoy file plus argument-selection logic buy nothing over "the committed `flag.txt` is the decoy," because the flag is a plain runtime file and the `.zipignore` exclusion already prevents leakage. Dropped in favor of the simpler committed-placeholder design |
| Runtime `-e FLAG=...` into the container (2025-era) | Plaintext flag in the process environment and every supervisor's compose file; couples the platform to a correct env injection; quackrates `ADR-0008` rejected the same shape for the same reasons |
| `--build-arg FLAG=...` | Flag lands in image history / `ARG` metadata; strictly worse than a file `COPY` under the digest-pinned pattern |
| Ship `libc.so.6` with the handout (usual pwn convention) | The intended solve never names a libc symbol; shipping it would be a gratuitous hint and a maintenance liability (version pinning, extraction from image) *(reversed by ADR-0003 once the win names libc; liability accepted)* |
| Bake the flag into the binary (stack-pwn convention) | Would couple every flag rotation to a recompile and defeat the runtime `open` design of `print_flag_report` (`ADR-0001`) |

## Consequences

- **Positive:** minimal moving parts — one committed file, a plain `COPY`, and a single `.zipignore` line as the safety control; argument-less `build_all.sh` always builds the decoy; player binary provably equals the deployed binary (image extraction); no plaintext flag in env, image history, or the zip; flag rotation is "overwrite `flag.txt`, rebuild."
- **Negative / trade-offs:** the deployment image is flag-specific (platform pulls a fresh image per rotation); the committed decoy `flag.txt` is public-facing by design; deploy-time rotation is a manual file swap + rebuild with no automation; the real flag's secrecy rests on two simple, visible, auditable disciplines — never committing it to `flag.txt`, and the `.zipignore` exclusion; `socat` as supervisor means no per-connection setuid dance — acceptable since `chal` is already the only identity the binary runs under; players who want to test against the exact server libc must extract it from the public base image themselves (the walkthrough mentions this one-liner).

## Validation / How This Is Verified

1. Argument-less `bash build_all.sh` on a clean clone bakes the committed decoy: assert the decoy string is in the image's `/app/flag.txt` and that the player zip contains no `flag.txt`.
2. Overwrite `flag.txt` with `WPCTF{real-test-flag}` and run `bash build.sh`: `exploit/solve.py` (from `ADR-0001` Validation §2) against the running container prints exactly that flag.
3. Unzip the player artifact: exactly `README.md`, `cellarkeeper` *(plus `libc.so.6` + `ld-linux-x86-64.so.2`, ADR-0003)*; `grep -r WPCTF` the zip finds only the README's `WPCTF{...}` format placeholder, never a flag *value* (the binary greps clean); `diff` the zipped binary against `docker cp` from the deployment image (byte-identical).
4. `grep -ri "FLAG" Dockerfile` → no env-var flag references; `docker history` of the deployment image → no flag string in any layer metadata beyond the `COPY`ed file.
5. Container runs as `chal` (`docker exec … id`), flag mode `0400` chal-owned, binary `0555` root-owned.

## Sources / Prior Art

- quackrates `ADR-0008` (WPCTF 2026, web medium): build-time flag rendering with committed decoy default and `build.sh` argument selection — the starting point we considered and then simplified past, because that challenge *processes* the flag at build (renders it into a served asset) whereas `cellarkeeper` only needs the flag present as a runtime file (`ADR-0001`), which a plain `COPY` of a committed decoy-placeholder achieves with no argument or selection logic.
- WPCTF 2025 pwn Dockerfiles: ubuntu runtime + unprivileged service user; handout = binary only.
- `pwnlemetry` Dockerfile's runtime `ADMIN_TOKEN` env injection — the shape this decision replaces.

## References / More Information

- [`ADR-0001`](./0001-cellar-ledger-archived-record-uaf-tcache-poisoning.md): why the binary is flag-independent and libc-agnostic *(libc-agnostic since superseded — see ADR-0003)*.
- Repo root `build_all.sh`: the argument-less caller that makes the decoy default load-bearing.
