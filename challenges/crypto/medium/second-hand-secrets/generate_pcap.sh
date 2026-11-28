#!/usr/bin/env bash
# Generate the committed player PCAP with Docker Compose or Podman Compose.
set -euo pipefail

challenge_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
compose_file="$challenge_dir/compose.yaml"
capture_dir="$challenge_dir/capture-output"
temporary_pcap="$capture_dir/evidence.pcapng.tmp"
player_pcap="$challenge_dir/player/evidence.pcapng"

if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
    compose=(docker compose)
elif command -v podman >/dev/null 2>&1 && podman compose version >/dev/null 2>&1; then
    compose=(podman compose)
elif command -v podman-compose >/dev/null 2>&1; then
    compose=(podman-compose)
else
    printf 'Neither Docker Compose nor Podman Compose is available.\n' >&2
    exit 1
fi

cleanup() {
    "${compose[@]}" -f "$compose_file" down --remove-orphans >/dev/null 2>&1 || true
}
trap cleanup EXIT

mkdir -p -- "$capture_dir"
rm -f -- "$temporary_pcap"

"${compose[@]}" -f "$compose_file" build telemetryd capture client
# STARTUP_TIME_MS overrides the epoch-ms boot instant; default to 10,814 seconds ago.
export STARTUP_TIME_MS="${STARTUP_TIME_MS:-$(python3 -c 'import time; print(time.time_ns() // 1_000_000 - 10_814_000)')}"
"${compose[@]}" -f "$compose_file" up -d telemetryd capture
"${compose[@]}" -f "$compose_file" run --rm --no-deps client
"${compose[@]}" -f "$compose_file" stop capture

if [[ ! -s "$temporary_pcap" ]]; then
    printf 'Capture sidecar did not produce a non-empty PCAPNG file.\n' >&2
    exit 1
fi

pcap_magic="$(od -An -tx1 -N4 "$temporary_pcap" | tr -d ' \n')"
if [[ "$pcap_magic" != '0a0d0d0a' ]]; then
    printf 'Capture output is not a PCAPNG file.\n' >&2
    exit 1
fi

python3 "$challenge_dir/exploit.py" --pcap "$temporary_pcap" --flag-file "$challenge_dir/flag.txt" >/dev/null
mv -- "$temporary_pcap" "$player_pcap"
printf 'Created %s\n' "$player_pcap"
