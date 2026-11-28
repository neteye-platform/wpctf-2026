#!/usr/bin/env bash

challenge_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
challenge_name="$(basename -- "$challenge_dir")"
archive="$challenge_dir/${challenge_name}.zip"

cp -r player "$challenge_name"
zip "${challenge_name}.zip"  -r "$challenge_name"
rm -rf "$challenge_name"

printf 'Created %s\n' "$archive"
