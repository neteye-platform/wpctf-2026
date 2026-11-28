# ADR-0008: Build-time pre-rendered flag image

- **Status:** Accepted (revised 2026-10-29: deployment default changed from decoy to production flag)
- **Date:** 2026-10-16
- **Deciders:** Challenge owner
- **Component:** Challenge build/deploy — flag delivery into the served JPG
- **Impact:** Challenge-wide (build harness, images, player drop)

## TL;DR

> In the context of delivering the flag into the protected JPG served by the resource server, we previously rendered it at container start from a `FLAG` environment variable. Because that put the plaintext flag into the runtime environment and coupled every run to a correct `-e FLAG=...`, we chose instead to render the flag onto the image at BUILD time and bake the resulting JPG into the container. The deployment image's flag is selected by a `build.sh` argument: with no argument the production flag from `flag.txt` ships (production-by-default), and a flag-string argument overrides it; the player zip is always built from the decoy. Accepted downside: the deployment image is flag-specific, and the decoy is a pre-rendered organizer artifact committed to the repo.

## Context

The resource server serves a single JPG whose pixels carry the flag. The earlier design (see `entrypoint.sh` step 11b) rendered `FLAG` (a runtime environment variable) onto `empty_flag.jpg` into `state/flag.jpg` on every boot, shipping both `render_flag.py` and the template inside every image and inside the player drop.

Two problems motivated the change: the plaintext flag existed in the container environment at runtime, and the rendering script plus template shipped to players even though they are organizer-only tooling. The owner requested that the flag be chosen at build time, that the only JPG present in the container and the zip be the build-generated flag image, and that the text-to-image script never reach the player zip.

## System Context / Component Relationships

**Boundary:** the build harness (`build.sh`, `scripts/make_dist.py`, `justfile`) that produces the backend image and the player zip, plus the pre-rendered flag assets under `assets/`.

| Other component or boundary | Relationship to scoped component | Interface and direction of data, control, or trust |
|---|---|---|
| `assets/` (render tool, template, images) | Scope depends on it | `organizer → build`: `render_flag.py` + `empty_flag.jpg` render the flag; `flag.decoy.jpg` is the committed decoy; `flag.jpg` (real) is used by the `just` dev recipes |
| Deployment image | Scope produces it | `build.sh → image`: the production flag (`flag.txt` by default, or the argument) is rendered by `render_flag.py` into the dist context; the decoy staged by `make_dist` is overwritten before the build |
| Player zip / self-build image | Scope produces it | `make_dist → dist/flag.jpg`: the DECOY image is staged as the only JPG; the zip is built from it BEFORE any real render |
| Resource server | Scope depends on it | `image → service`: reads `/opt/challenge/state/flag.jpg` (baked), no runtime render |

## Decision

**The flag is rendered onto the served JPG at build time and baked into the image; it is never a runtime input. The deployment flag is selected by a `build.sh` argument, defaulting to the production flag from `flag.txt`.**

- `render_flag.py` and `empty_flag.jpg` live in `assets/` (a sibling of `src/`/`dist/`), are organizer-only, and ship in no image and no zip.
- `build.sh [FLAG_STRING]`: with **no argument** `flag.txt` supplies the production flag, rendered into `dist/flag.jpg` for the deployment image (production-by-default; a missing `flag.txt` fails the build loudly); with a **flag-string argument** `render_flag.py` renders that string instead.
- The Dockerfiles `COPY flag.jpg /opt/challenge/state/flag.jpg`; they no longer copy the render tool or template, and `entrypoint.sh` no longer renders or references `FLAG`.
- `scripts/make_dist.py` stages the DECOY as the single `dist/flag.jpg`. `build.sh` zips the player drop from that decoy **before** rendering any real flag, so the real flag can never enter the zip.
- `assets/` is excluded by `.dockerignore`/`.zipignore` and the staged `src/flag.jpg` (used by the `just` dev recipes) is git-ignored.

## Alternatives Considered

| Option | Why it was not chosen |
|---|---|
| Render at container start from `-e FLAG=...` (previous design) | Puts the plaintext flag in the runtime environment and couples every run to a correct flag var; ships the render tool + template everywhere |
| Pass `FLAG` as a Docker `--build-arg` and render inside the Dockerfile | The flag string lands in image/build history and `ARG` metadata unless carefully scrubbed; still needs the tool in the build context |
| Keep rendering in the Dockerfile but delete the tool afterward | The script would still ship in the player self-build Dockerfile/context, which the owner explicitly disallowed |

## Consequences

- **Positive:** no plaintext flag in the container environment; the only JPG in the container and the zip is the build-generated flag image; the render tool/template never ship; the player zip always carries the decoy; the deployment flag is a single explicit `build.sh` argument.
- **Negative / trade-offs:** the deployment image is flag-specific; the decoy `assets/flag.decoy.jpg` is committed to the organizer repo; rendering the real flag requires Python + Pillow on the build host (`build.sh` bootstraps a venv if Pillow is absent).
- **Follow-ups:** none required.

## Validation / How This Is Verified

- **Method:** run `build.sh` with no argument (production flag from `flag.txt`) and with a flag string (override); inspect the zip and the running deployment image; build from the `just` dev path and run the full-chain PoC.
- **Pass condition / evidence:** the player zip contains exactly one JPG (`flag.jpg`) whose checksum equals `assets/flag.decoy.jpg`, for both no-arg and flag-arg builds; `build.sh` (no arg) produces an image serving the `flag.txt` flag while `build.sh 'WPCTF{…}'` serves the rendered override; `dist/` contains no `render_flag.py` or `empty_flag.jpg`; the running container serves `image/jpeg` and the PoC reports `FULL CHAIN SOLVED`. Evidence recorded in the implementation commit carrying the trailer `Implements ADR-0008`.

## Sources / Prior Art

- None (internal build-pipeline decision).

## References / More Information

- **Code/configuration/test:** implemented by [`assets/render_flag.py`](../../assets/render_flag.py), [`scripts/make_dist.py`](../../scripts/make_dist.py), [`build.sh`](../../build.sh), [`justfile`](../../justfile), [`src/Dockerfile`](../../src/Dockerfile), [`src/Dockerfile.dist`](../../src/Dockerfile.dist), and [`src/entrypoint.sh`](../../src/entrypoint.sh).
- **Related ADRs:** [`ADR-0004`](./0004-multi-service-exploit-chain.md), [`ADR-0005`](./0005-caddy-two-origin-reverse-proxy.md)
- **CVE/advisory:** None
- **Write-up:** None
</content>
</invoke>
