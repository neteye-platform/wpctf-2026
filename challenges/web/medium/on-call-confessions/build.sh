#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

CHALLENGE_NAME="$(basename "$PWD")"
IMAGE="wpctf2026-challenges:${CHALLENGE_NAME}"
ZIP="${PWD}/${CHALLENGE_NAME}.zip"

CONTAINER="docker"
if ! command -v docker >/dev/null 2>&1; then
    CONTAINER="podman"
fi

FLAG="WPCTF{redacted}"
if [[ -f flag.txt ]]; then
    FLAG="$(tr -d '\n' < flag.txt)"
fi

$CONTAINER build . -t "$IMAGE" \
    --build-arg "FLAG=${FLAG}"

rm -f "$ZIP"
zip -r "$ZIP" . -x@.zipignore

echo "$IMAGE"
echo "$ZIP"
