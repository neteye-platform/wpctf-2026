#!/usr/bin/env bash

set -euo pipefail

# Resolve the challenge directory from the script itself: $0 is "./build.sh"
# under build_all.sh, which made the name "." and the image tag invalid.
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"
CHALLENGE_NAME="$(basename -- "$SCRIPT_DIR")"

# Select container engine
CONTAINER="docker"
if ! which docker 2> /dev/null ; then
    CONTAINER=podman
fi

# Create docker container
FLAG="$(cat flag.txt)"
$CONTAINER build . -t "wpctf2026-challenges:$CHALLENGE_NAME" --build-arg "FLAG=$FLAG" --no-cache

# Create zip file
rm -f "$CHALLENGE_NAME.zip"
mkdir -p "$CHALLENGE_NAME"
cp -r src "$CHALLENGE_NAME"
cp Dockerfile .dockerignore supervisord.conf nginx.conf README.md "$CHALLENGE_NAME"
zip -r "$CHALLENGE_NAME.zip" "$CHALLENGE_NAME" \
    -x '*/node_modules/*' -x '*/dist/*' -x '*/data/*' -x '*.db' -x '*/init.final.sql' \
    -x '*.tsbuildinfo' -x '*/.DS_Store' -x '*/coverage/*' -x '*/tests/*' -x '*/flag.txt' \
    -x '*/.git/*' -x '*/.vscode/*' -x '*/.idea/*'
rm -rf "$CHALLENGE_NAME"


echo "wpctf2026-challenges:$CHALLENGE_NAME"
echo "$CHALLENGE_NAME.zip"
