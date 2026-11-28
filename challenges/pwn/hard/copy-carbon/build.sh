#!/usr/bin/env bash
#
# Builds the Copy Carbon challenge:
#   - docker image  wpctf2026-challenges:copy-carbon  (remote service, sandboxed)
#   - copy-carbon.zip  handout: binary + matching libc/ld + Dockerfile + source
#
set -euo pipefail

CHALLENGE_NAME="copy-carbon"
IMAGE_NAME="wpctf2026-challenges:${CHALLENGE_NAME}"
FLAG="$(cat flag.txt)"

CONTAINER_RUNTIME="podman"
if command -v docker &>/dev/null; then
    CONTAINER_RUNTIME="docker"
fi

echo "[*] compiling hardened binary (Dockerfile.build export)"
rm -rf "${CHALLENGE_NAME}"
"$CONTAINER_RUNTIME" build --file Dockerfile.build -o "${CHALLENGE_NAME}" .

echo "[*] building runtime image ${IMAGE_NAME}"
"$CONTAINER_RUNTIME" build --file Dockerfile \
    --build-arg FLAG="${FLAG}" \
    --tag "${IMAGE_NAME}" "./${CHALLENGE_NAME}"

echo "[*] extracting the matching libc / ld from the image"
stage="$(mktemp -d)"
cid="$("$CONTAINER_RUNTIME" create "${IMAGE_NAME}")"
trap '"$CONTAINER_RUNTIME" rm "$cid" >/dev/null 2>&1 || true; rm -rf "$stage"' EXIT
"$CONTAINER_RUNTIME" cp "${cid}:/usr/lib/x86_64-linux-gnu/libc.so.6"        "${stage}/libc.so.6"
"$CONTAINER_RUNTIME" cp "${cid}:/usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2" "${stage}/ld-linux-x86-64.so.2"

echo "[*] packaging ${CHALLENGE_NAME}.zip"
install -m 0755 "${CHALLENGE_NAME}/copy_carbon" "${stage}/copy_carbon"
install -m 0644 Dockerfile                      "${stage}/Dockerfile"
install -m 0644 src/copy_carbon.c               "${stage}/copy_carbon.c"

zip_path="${PWD}/${CHALLENGE_NAME}.zip"
rm -f "$zip_path"
( cd "$stage" && zip -q -X "$zip_path" \
      copy_carbon libc.so.6 ld-linux-x86-64.so.2 Dockerfile copy_carbon.c )

# guard: fail if the handout ever gains unexpected / missing entries
expected="Dockerfile
copy_carbon
copy_carbon.c
ld-linux-x86-64.so.2
libc.so.6"
actual="$(unzip -Z1 "$zip_path" | LC_ALL=C sort)"
if [ "$actual" != "$(printf '%s' "$expected" | LC_ALL=C sort)" ]; then
    echo "[!] unexpected handout contents (aborting):" >&2
    printf '%s\n' "$actual" >&2
    exit 1
fi
echo "[*] handout verified"

# keep the tree clean (binary lives only inside image + zip)
rm -rf "${CHALLENGE_NAME}"

echo "[+] done: image ${IMAGE_NAME}, handout ${CHALLENGE_NAME}.zip"
