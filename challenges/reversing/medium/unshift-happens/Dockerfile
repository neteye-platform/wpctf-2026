# syntax=docker/dockerfile:1
# ---- build stage: compile the stripped controller and bake the recording ----
FROM gcc:14.2.0-bookworm@sha256:b99b86a28812b1e6453a231a947dc43d76fe192788a12f344a9b568bf9f5d24c AS build

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3=3.11.2-1+b1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY src/controller.c ./src/controller.c
COPY tools/gen_recording.py ./tools/gen_recording.py
COPY flag.txt ./flag.txt

# stripped, optimized ELF x86-64; no debug info, no symbols
RUN gcc -O2 -std=c11 -Wall -Wextra -s -o controller src/controller.c

# deterministic recording derived from the flag (fixed event sequence)
RUN python3 tools/gen_recording.py flag.txt cycle.rec

# ---- runtime stage: serve the controller over TCP via socat ----
FROM debian:bookworm-20250811-slim@sha256:b1a741487078b369e78119849663d7f1a5341ef2768798f7b7406c4240f86aef AS runtime

RUN apt-get update \
    && apt-get install -y --no-install-recommends socat=1.7.4.4-2 \
    && rm -rf /var/lib/apt/lists/*

RUN useradd -m -s /usr/sbin/nologin ctf

WORKDIR /app
COPY --from=build --chown=root:root --chmod=755 /build/controller /app/controller
COPY --from=build --chown=root:root --chmod=644 /build/cycle.rec   /app/cycle.rec

EXPOSE 27391
USER ctf

CMD ["socat", "-T", "60", "TCP-LISTEN:27391,reuseaddr,fork", "EXEC:/app/controller"]
