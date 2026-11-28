#!/usr/bin/env bash
#
# Copy Carbon - instance control (organizer-only; NOT part of the handout).
#
# Quick on/off for the exposed challenge instance. The container runs the image
# built by ../build.sh (which bakes the REAL flag from ../flag.txt into
# /reports/maintenance_report.txt). Players connect over TCP and run their
# open/read/write exploit against it.
#
# Usage:
#   ./instance.sh up [port]     start the instance (default port 9999)
#   ./instance.sh down          stop and remove the instance
#   ./instance.sh status        show whether it is running + how to reach it
#   ./instance.sh logs          follow the container logs (Ctrl-C to detach)
#   ./instance.sh restart [port] down then up
#   ./instance.sh rebuild       rebuild the image (../build.sh) then up
#
# Config via environment (optional):
#   PORT   host port to expose           (default 9999)
#   BIND   host address to bind          (default 0.0.0.0 = reachable on LAN;
#                                          use 127.0.0.1 to keep it local)
#
set -euo pipefail

# ---- locate paths --------------------------------------------------------
DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHAL_DIR="$(dirname "$DEPLOY_DIR")"          # .../copy-carbon

IMAGE_NAME="wpctf2026-challenges:copy-carbon"
CONTAINER_NAME="copy-carbon-instance"
CONTAINER_PORT=9999                           # EXPOSE in the Dockerfile

PORT="${PORT:-9999}"
BIND="${BIND:-0.0.0.0}"

# ---- container runtime (match build.sh preference) -----------------------
RUNTIME="podman"
if command -v docker &>/dev/null; then
    RUNTIME="docker"
fi

die()  { echo "[!] $*" >&2; exit 1; }
info() { echo "[*] $*"; }
ok()   { echo "[+] $*"; }

image_exists()     { "$RUNTIME" image inspect "$IMAGE_NAME"      &>/dev/null; }
container_exists() { "$RUNTIME" container inspect "$CONTAINER_NAME" &>/dev/null; }
container_running(){ [ "$("$RUNTIME" inspect -f '{{.State.Running}}' "$CONTAINER_NAME" 2>/dev/null)" = "true" ]; }

build_image() {
    info "building image via build.sh (this bakes the real flag from flag.txt)"
    ( cd "$CHAL_DIR" && ./build.sh )
}

print_reach() {
    echo
    ok "instance '$CONTAINER_NAME' is up: ${BIND}:${PORT} -> container:${CONTAINER_PORT}"
    echo "    players connect with:   ./exploit.py <host> ${PORT}"
    echo "    quick smoke test:       nc <host> ${PORT}"
    if [ "$BIND" = "0.0.0.0" ]; then
        echo "    reachable on this host's addresses:"
        for ip in $(hostname -I 2>/dev/null); do
            case "$ip" in
                172.1[78].0.1|172.1[78].*.1) ;;   # skip docker bridge gateways
                *) echo "        $ip:${PORT}" ;;
            esac
        done
    else
        echo "    bound to ${BIND} only (not exposed on the LAN)"
    fi
}

cmd_up() {
    [ -n "${1:-}" ] && PORT="$1"
    image_exists || { info "image not found"; build_image; }

    if container_exists; then
        if container_running; then
            info "already running"; cmd_status; return 0
        fi
        info "removing stale stopped container"
        "$RUNTIME" rm "$CONTAINER_NAME" >/dev/null
    fi

    info "starting instance on ${BIND}:${PORT}"
    "$RUNTIME" run -d \
        --name "$CONTAINER_NAME" \
        -p "${BIND}:${PORT}:${CONTAINER_PORT}" \
        "$IMAGE_NAME" >/dev/null

    sleep 1
    container_running || { "$RUNTIME" logs "$CONTAINER_NAME" >&2 || true; die "container failed to start"; }
    print_reach
}

cmd_down() {
    if container_exists; then
        info "stopping and removing '$CONTAINER_NAME'"
        "$RUNTIME" rm -f "$CONTAINER_NAME" >/dev/null
        ok "instance down"
    else
        info "no instance to stop"
    fi
}

cmd_status() {
    if container_running; then
        local map
        map="$("$RUNTIME" port "$CONTAINER_NAME" "${CONTAINER_PORT}/tcp" 2>/dev/null | head -1)"
        ok "running  (published: ${map:-unknown})"
    elif container_exists; then
        info "exists but STOPPED (run: $0 up)"
    else
        info "not running"
    fi
}

cmd_logs() {
    container_exists || die "no instance; start it with: $0 up"
    exec "$RUNTIME" logs -f "$CONTAINER_NAME"
}

case "${1:-}" in
    up)       shift; cmd_up "${1:-}";;
    down)     cmd_down;;
    status)   cmd_status;;
    logs)     cmd_logs;;
    restart)  shift; cmd_down; cmd_up "${1:-}";;
    rebuild)  cmd_down; build_image; cmd_up;;
    *)        sed -n '2,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 1;;
esac
