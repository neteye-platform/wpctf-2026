#!/usr/bin/env bash
#
# Builds the MorphVM challenge:
#   - morphvm.zip with the offline handout (the stripped morphvm binary only)
#
# The binary is compiled from flag.txt inside a pinned container
# (Dockerfile.build), so the handout does not depend on the host toolchain.
#
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

CHALLENGE_NAME=$(basename "$PWD")

FLAG=$(tr -d '\r\n' < flag.txt)
if [[ ! "$FLAG" =~ ^WPCTF\{.*\}$ ]]; then
    echo "Invalid flag format, must be WPCTF{...}" >&2
    exit 1
fi
if [ "${#FLAG}" -ne 32 ]; then
    echo "Invalid flag length ${#FLAG}, the VM checks exactly 32 bytes" >&2
    exit 1
fi

CONTAINER_RUNTIME="podman"
if command -v docker &>/dev/null; then
    CONTAINER_RUNTIME="docker"
fi

stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT

echo "[*] compiling morphvm with ${CONTAINER_RUNTIME} (Dockerfile.build export)"
"$CONTAINER_RUNTIME" build --file Dockerfile.build -o "${stage}/out" .

binary="${stage}/out/morphvm"
[ -s "$binary" ] || { echo "[!] build failed: morphvm missing or empty" >&2; exit 1; }
head -c 4 "$binary" | grep -aq $'\x7fELF' || { echo "[!] build failed: morphvm is not an ELF" >&2; exit 1; }

# assemble the handout with normalized, deterministic permissions
echo "[*] packaging ${CHALLENGE_NAME}.zip"
mkdir "${stage}/pkg"
install -m 0755 "$binary" "${stage}/pkg/morphvm"

zip_path="${PWD}/${CHALLENGE_NAME}.zip"
rm -f "$zip_path"
( cd "${stage}/pkg" && zip -q -X "$zip_path" morphvm )

# guard: fail the build if the handout ever gains stale/extra or misses files
expected="morphvm"
actual="$(unzip -Z1 "$zip_path" | LC_ALL=C sort)"
if [ "$actual" != "$expected" ]; then
    echo "[!] unexpected handout contents (aborting):" >&2
    printf '%s\n' "$actual" >&2
    exit 1
fi
echo "[*] handout verified: morphvm only"

echo "[+] done: handout ${CHALLENGE_NAME}.zip"
