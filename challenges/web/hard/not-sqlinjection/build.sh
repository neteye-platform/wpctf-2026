#!/bin/bash
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
CHALLENGE_NAME=$(basename "$SCRIPT_DIR")
WORK_DIR=$(mktemp -d)

cleanup() {
  rm -rf -- "$WORK_DIR"
}
trap cleanup EXIT

FLAG=$(tr -d '\r\n' < "$SCRIPT_DIR/flag.txt")
cp -a "$SCRIPT_DIR/." "$WORK_DIR/"
cd "$WORK_DIR"

while IFS= read -r pattern; do
  pattern=$(printf '%s' "$pattern" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')
  if [[ -z "$pattern" || "$pattern" == \#* ]]; then
    continue
  fi
  find . -name "$pattern" -exec rm -rf -- {} + 2>/dev/null || true
done < .zipignore

rm -f -- "$SCRIPT_DIR/$CHALLENGE_NAME.zip"
zip -qr "$SCRIPT_DIR/$CHALLENGE_NAME.zip" .
docker build --platform linux/amd64 --no-cache --build-arg "FLAG=$FLAG" \
  --tag "wpctf2026-challenges:$CHALLENGE_NAME" \
  --file Dockerfile .
