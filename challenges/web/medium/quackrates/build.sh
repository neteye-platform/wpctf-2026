#!/usr/bin/env bash
set -euo pipefail

# QuackRates CTF — repo build harness entry point (invoked by ../../../build_all.sh).
#
# Usage:
#   ./build.sh                 # PRODUCTION flag (from flag.txt) rendered + baked
#   ./build.sh 'WPCTF{real}'   # explicit flag string override
#
# The optional first argument overrides the flag STRING for the final deployment
# image; with no argument the production flag from flag.txt is used, so the
# container always ships a real flag by default. The player zip is ALWAYS built
# from the committed decoy and can never carry the real flag. The flag is chosen
# at BUILD time (pre-rendered into the served JPG, see ADR-0008); it is never
# injected at runtime. Structure mirrors the other web/medium challenge's
# build.sh.
#
# Produces:
#   - <challenge>.zip                         (player source drop == dist/, decoy flag)
#   - wpctf2026-challenges:<challenge>         (deployment image; real flag iff arg given)

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"
CHALLENGE_NAME="$(basename -- "$SCRIPT_DIR")"
IMAGE_TAG="wpctf2026-challenges:$CHALLENGE_NAME"

# Flag string for the deployment image: explicit argument, else the production
# flag from flag.txt (the container ships a real flag by default).
FLAG_ARG="${1:-}"
if [[ -z "$FLAG_ARG" ]]; then
    if [[ ! -f "$SCRIPT_DIR/flag.txt" ]]; then
        echo "no flag argument and no flag.txt; cannot bake a production flag" >&2
        exit 1
    fi
    FLAG_ARG="$(tr -d '\n' < "$SCRIPT_DIR/flag.txt")"
fi

# Select container engine (docker, falling back to podman).
CONTAINER="docker"
if ! which docker >/dev/null 2>&1; then
    CONTAINER="podman"
fi

# Validate the provided flag (only when one is given).
if [[ -n "$FLAG_ARG" && ! "$FLAG_ARG" =~ ^WPCTF\{.*\}$ ]]; then
    echo "invalid flag format, expected WPCTF{...}" >&2
    exit 1
fi

# 1. Regenerate the player drop (./dist): tests/ and solve/ excluded, comments
#    stripped, DECOY flag staged as dist/flag.jpg.
python3 scripts/make_dist.py

# 2. Player source zip — built from the DECOY dist BEFORE any real flag is
#    rendered, so the zip can never carry the real flag. Honors .zipignore.
ZIP="$SCRIPT_DIR/$CHALLENGE_NAME.zip"
rm -f "$ZIP"
excludes=()
if [[ -f "$SCRIPT_DIR/.zipignore" ]]; then
    while IFS= read -r pattern || [[ -n "$pattern" ]]; do
        [[ -z "$pattern" || "$pattern" =~ ^# ]] && continue
        excludes+=(-x "$pattern" "$pattern/*")
    done < "$SCRIPT_DIR/.zipignore"
fi
( cd "$SCRIPT_DIR/dist" && zip -q -r -X -FS "$ZIP" . "${excludes[@]}" )
echo "built $CHALLENGE_NAME.zip (decoy flag)"

# 3. Render the REAL flag (argument or flag.txt) into the dist build context,
#    AFTER the decoy zip above, so the real flag never enters the zip.
PYTHON=python3
if ! python3 -c "import PIL" >/dev/null 2>&1; then
    [[ -d "$SCRIPT_DIR/.venv" ]] || python3 -m venv "$SCRIPT_DIR/.venv"
    "$SCRIPT_DIR/.venv/bin/pip" install --quiet -r "$SCRIPT_DIR/requirements.txt"
    PYTHON="$SCRIPT_DIR/.venv/bin/python3"
fi
FLAG="$FLAG_ARG" \
    FLAG_TEMPLATE="$SCRIPT_DIR/assets/empty_flag.jpg" \
    FLAG_IMAGE_PATH="$SCRIPT_DIR/dist/flag.jpg" \
    "$PYTHON" "$SCRIPT_DIR/assets/render_flag.py"

# 4. Caddy access log on both origins, in the deployment image only.
sed -i 's/^\ttls internal$/&\n\tlog {\n\t\toutput stdout\n\t\tformat json\n\t}/' \
    "$SCRIPT_DIR/dist/caddy/Caddyfile"

# 5. Deployment image, built from the player-facing dist/ (context = dist/).
$CONTAINER build --no-cache -t "$IMAGE_TAG" -f "$SCRIPT_DIR/dist/Dockerfile" "$SCRIPT_DIR/dist"

echo "$IMAGE_TAG (production flag)"
echo "$CHALLENGE_NAME.zip"
