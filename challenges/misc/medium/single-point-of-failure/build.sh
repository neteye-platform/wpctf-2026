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

# Create docker image, the flag is passed as a build secret
DOCKER_BUILDKIT=1 $CONTAINER build --no-cache --secret id=flag,src=flag.txt -t "wpctf2026-challenges:$CHALLENGE_NAME" .

# Create zip file
rm -f "$CHALLENGE_NAME.zip"
zip -r "$CHALLENGE_NAME.zip" . -x@.zipignore

echo "wpctf2026-challenges:$CHALLENGE_NAME"
echo "$CHALLENGE_NAME.zip"
