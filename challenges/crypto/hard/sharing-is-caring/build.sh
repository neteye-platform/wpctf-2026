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

# Copy assets
cp -r ../../../../assets challenge

# Create docker container
# 32 hex chars; od reads a bounded amount, so pipefail never sees SIGPIPE
FLASK_SESSION_KEY="$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n')"
FLAG="$(cat flag.txt)"
$CONTAINER build . -t "wpctf2026-challenges:$CHALLENGE_NAME" --build-arg "FLAG=$FLAG" --build-arg "FLASK_SESSION_KEY=$FLASK_SESSION_KEY"

# Create zip file
rm -f "$CHALLENGE_NAME.zip"
mkdir -p "$CHALLENGE_NAME/share"
cp challenge/requirements.txt challenge/sign.py "$CHALLENGE_NAME"
cp challenge/share/*.py "$CHALLENGE_NAME/share"
cp README.md "$CHALLENGE_NAME"
zip -r "$CHALLENGE_NAME.zip" "$CHALLENGE_NAME" -x '*/__pycache__/*' -x '*/tests/*'
rm -rf "$CHALLENGE_NAME"


echo "wpctf2026-challenges:$CHALLENGE_NAME"
echo "$CHALLENGE_NAME.zip"
