#!/usr/bin/env bash
#
# Builds the Unshift Happens challenge:
#   - a docker image tagged wpctf2026-challenges:unshift-happens (remote instance)
#   - unshift-happens.zip with the offline handout (controller + cycle.rec + spec)
#
set -euo pipefail

CHALLENGE_NAME="unshift-happens"
IMAGE_NAME="wpctf2026-challenges:${CHALLENGE_NAME}"

CONTAINER_RUNTIME="podman"
if command -v docker &>/dev/null; then
    CONTAINER_RUNTIME="docker"
fi

echo "[*] building image ${IMAGE_NAME} with ${CONTAINER_RUNTIME}"
"$CONTAINER_RUNTIME" build --tag "$IMAGE_NAME" .

# extract the exact artifacts the players receive from the built image
echo "[*] extracting handout artifacts"
tmp_container_id=$("$CONTAINER_RUNTIME" create "$IMAGE_NAME")
stage="$(mktemp -d)"
trap '"$CONTAINER_RUNTIME" rm "$tmp_container_id" >/dev/null 2>&1 || true; rm -rf "$stage"' EXIT

"$CONTAINER_RUNTIME" cp "${tmp_container_id}:/app/controller" ./controller
"$CONTAINER_RUNTIME" cp "${tmp_container_id}:/app/cycle.rec"  ./cycle.rec

# assemble the handout with normalized, deterministic permissions
# (controller executable 0755; data readable 0644)
echo "[*] packaging ${CHALLENGE_NAME}.zip"
install -m 0755 controller          "${stage}/controller"
install -m 0644 cycle.rec           "${stage}/cycle.rec"
install -m 0644 recording_format.md "${stage}/recording_format.md"

zip_path="${PWD}/${CHALLENGE_NAME}.zip"
rm -f "$zip_path"
( cd "$stage" && zip -q -X "$zip_path" controller cycle.rec recording_format.md )

# guard: fail the build if the handout ever gains stale/extra or misses files
expected="controller
cycle.rec
recording_format.md"
actual="$(unzip -Z1 "$zip_path" | LC_ALL=C sort)"
if [ "$actual" != "$(printf '%s' "$expected" | LC_ALL=C sort)" ]; then
    echo "[!] unexpected handout contents (aborting):" >&2
    printf '%s\n' "$actual" >&2
    exit 1
fi
echo "[*] handout verified: controller, cycle.rec, recording_format.md only"

# keep the tree clean: the extracted binary lives only inside the zip
rm -f ./controller

echo "[+] done: image ${IMAGE_NAME}, handout ${CHALLENGE_NAME}.zip"
