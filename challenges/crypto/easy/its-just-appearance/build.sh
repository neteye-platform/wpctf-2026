#!/usr/bin/env bash

set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

CHALLENGE_NAME=$(basename "$PWD")
ZIP="$PWD/$CHALLENGE_NAME.zip"
VENV="$PWD/.venv"
PYTHON="$VENV/bin/python3"

# steghide is not packaged for Rocky Linux 9; tools/steghide stands in for it.
export PATH="$PWD/tools:$PATH"

if ! python3 -c 'import sys; raise SystemExit(sys.version_info < (3, 9))'; then
    echo "error: python3 >= 3.9 is required, found $(python3 -V 2>&1)." >&2
    echo "       a local venv cannot upgrade the interpreter -- install Python 3.9+." >&2
    exit 1
fi

# Recreate ./.venv unless it already provides a usable interpreter.
if ! "$PYTHON" -c 'import sys; raise SystemExit(sys.version_info < (3, 9))' 2>/dev/null; then
    rm -rf "$VENV"
    python3 -m venv "$VENV"
fi
"$PYTHON" -m pip install --quiet -r requirements.txt

# Generate the player artifact <challenge-name>.jpg.
"$PYTHON" generate.py

# Sanity check: the artifact must actually solve before we ship it.
"$PYTHON" solve.py "$CHALLENGE_NAME.jpg" --flag-file flag.txt

rm -f "$ZIP"
zip -q -j -X "$ZIP" "$CHALLENGE_NAME.jpg"

echo "Built $ZIP"
