#!/usr/bin/env bash

set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

CHALLENGE_NAME=$(basename "$PWD")
CLIP="flip-reset.mp4"
ZIP="$PWD/$CHALLENGE_NAME.zip"


if [ ! -f "$CLIP" ]; then
    echo "error: $CLIP not found -- place the clip next to build.sh." >&2
    exit 1
fi

rm -f "$ZIP"
zip -q -j -X "$ZIP" "$CLIP"

echo "Built $ZIP"
