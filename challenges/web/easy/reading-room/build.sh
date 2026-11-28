#!/bin/bash
set -euo pipefail

CHALLENGE_NAME=${PWD##*/}
SCRIPT_DIR=$(pwd)
IMAGE_REPO="wpctf2026-challenges"

TARGET=${1:-all}

if ! [[ $(tr -d '\n' < flag.txt) =~ ^WPCTF\{.*\}$ ]]; then
    echo "invalid flag format, expected WPCTF{...}" >&2
    exit 1
fi

# the portal ships the shared WP CTF theme; it is vendored from the repo-root
# assets/ on every build so src/ stays self-contained for zip and docker.
sync_assets() {
    local assets_src="$SCRIPT_DIR/../../../../assets" assets_dst="$SCRIPT_DIR/src/portal/assets"
    [[ -d "$assets_src" ]] || { echo "shared assets dir missing: $assets_src" >&2; exit 1; }
    mkdir -p "$assets_dst"
    # template.html.jinja is the main-site scaffold, not a runtime asset
    rsync -a --delete --delete-excluded --exclude template.html.jinja "$assets_src/" "$assets_dst/"
}

build_zip() {
    sync_assets
    local zip_path="$SCRIPT_DIR/$CHALLENGE_NAME.zip" work_dir
    work_dir=$(mktemp -d)
    # path interpolated at set-time; a $work_dir reference would be unbound at script exit
    trap "rm -rf '$work_dir'" EXIT

    local -a excludes=()
    while IFS= read -r pattern || [[ -n "$pattern" ]]; do
        [[ -z "$pattern" || "$pattern" =~ ^# ]] && continue
        excludes+=(--exclude "$pattern")
    done < .zipignore

    rsync -a "${excludes[@]}" "$SCRIPT_DIR/" "$work_dir/"
    (cd "$work_dir" && zip -q -r -X -FS "$zip_path" .)

    echo "built $CHALLENGE_NAME.zip"
}

build_docker() {
    sync_assets
    local tag="$IMAGE_REPO:$CHALLENGE_NAME"
    docker build --load --no-cache --secret "id=flag,src=$SCRIPT_DIR/flag.txt" --tag "$tag" .
    echo "built $tag ($(docker images -q "$tag"))"
}

case "$TARGET" in
    zip)    build_zip ;;
    docker) build_docker ;;
    all)    build_zip; build_docker ;;
    *)      echo "usage: $0 [zip|docker|all]" >&2; exit 2 ;;
esac

echo "local test: docker compose up -d (egress blocking is the deploy platform's job)"
