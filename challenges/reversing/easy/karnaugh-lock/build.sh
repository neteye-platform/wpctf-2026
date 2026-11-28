#!/usr/bin/env bash

set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

CHALLENGE_NAME=$(basename "$PWD")

rm -f "$CHALLENGE_NAME.zip"
zip -r "$CHALLENGE_NAME.zip" . -x@.zipignore
