#!/usr/bin/env bash

cd "$(dirname -- "$0")" || exit 1
CHALLENGE_NAME=$(basename -- "$(pwd)")

# Select container engine
CONTAINER="docker"
if ! which docker 2> /dev/null ; then
    CONTAINER=podman
fi

# Create docker container
FLAG="$(cat flag.txt)"
$CONTAINER build . -t "wpctf2026-challenges:$CHALLENGE_NAME" --build-arg "FLAG=$FLAG" --no-cache

echo "wpctf2026-challenges:$CHALLENGE_NAME"
