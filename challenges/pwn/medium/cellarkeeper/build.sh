#!/usr/bin/env bash

set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

CHALLENGE_NAME=$(basename "$PWD")

FLAG=$(tr -d '\n' < flag.txt)
if [[ ! "$FLAG" =~ ^WPCTF\{.*\}$ ]]; then
    echo "Invalid flag format, must be WPCTF{...}" >&2
    exit 1
fi

# Select container engine
CONTAINER="docker"
if ! command -v docker > /dev/null 2>&1; then
    CONTAINER=podman
fi

# --- Artifact 1: production image (REAL flag) -------------------------------
# Build the deployment image. The flag is a plain file embedded in the image at
# runtime path /app/flag.txt via `COPY flag.txt` in the Dockerfile (NOT a build
# secret: a BuildKit secret mount is build-time only and never persists into the
# image, so it cannot serve the binary's runtime open("/app/flag.txt")).
# See docs/adr/0002-binary-handout-build-time-flag.md.
$CONTAINER build --no-cache -t "wpctf2026-challenges:$CHALLENGE_NAME" .

# Extract the compiled binary and the exact libc + dynamic loader so the four
# handout files are provably the ones the service runs (ADR-0003: the win names
# libc gadgets, so libc.so.6 + ld-linux-x86-64.so.2 ship alongside).
# NOTE: copy the loader's canonical path — /lib64/ld-linux-x86-64.so.2 is a
# 44-byte symlink, and some podman cp versions copy the link instead of the
# file, leaving no usable destination file behind.
rm -f "$CHALLENGE_NAME" libc.so.6 ld-linux-x86-64.so.2
CID=$($CONTAINER create "wpctf2026-challenges:$CHALLENGE_NAME")
$CONTAINER cp "$CID:/app/$CHALLENGE_NAME" "$CHALLENGE_NAME"
$CONTAINER cp "$CID:/usr/lib/x86_64-linux-gnu/libc.so.6" libc.so.6
$CONTAINER cp "$CID:/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2" ld-linux-x86-64.so.2
$CONTAINER rm "$CID"

# Fail here, not at the zip step: every extracted artifact must be a real file.
for f in "$CHALLENGE_NAME" libc.so.6 ld-linux-x86-64.so.2; do
    [ -s "$f" ] || { echo "extraction failed: $f missing or empty" >&2; exit 1; }
    head -c 4 "$f" | grep -aq $'\x7fELF' || { echo "extraction failed: $f is not an ELF" >&2; exit 1; }
done

# --- Artifact 2: player zip (placeholder flag only) -------------------------
# Stage exactly the handout in dist/: README + binary + libc + loader, plus the
# committed placeholder dist/flag.txt. Staging from dist/ (never ".") keeps
# exploit code, src/ and the Dockerfile out of the zip by construction, and the
# real root flag.txt can never slip in. dist/ is excluded from the docker build
# context by .dockerignore's wildcard.
rm -f "$CHALLENGE_NAME.zip"
cp README.md "$CHALLENGE_NAME" libc.so.6 ld-linux-x86-64.so.2 dist/
zip -j "$CHALLENGE_NAME.zip" dist/*
# Drop the staged copies; dist/ keeps only the committed placeholder flag.
rm -f dist/README.md dist/"$CHALLENGE_NAME" dist/libc.so.6 dist/ld-linux-x86-64.so.2

echo "wpctf2026-challenges:$CHALLENGE_NAME"
echo "$CHALLENGE_NAME.zip"
echo "$CHALLENGE_NAME"
