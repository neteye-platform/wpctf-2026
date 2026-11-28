#!/usr/bin/env bash
set -euo pipefail

# Run from this directory, whatever the current directory is.
cd "$(dirname "${BASH_SOURCE[0]}")"
CHALLENGE_NAME="$(basename "$PWD")"

# Select container engine
CONTAINER="docker"
if ! command -v docker > /dev/null 2>&1; then
    CONTAINER="podman"
fi

# The image tag can be overridden, the default follows the other challenges.
IMAGE="${IMAGE:-wpctf2026-challenges:$CHALLENGE_NAME}"

FLAG="$(cat flag.txt)"
$CONTAINER build . -t "wpctf2026-challenges:$CHALLENGE_NAME" --build-arg "FLAG=$FLAG"
