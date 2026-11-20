#!/bin/sh
# Build dist/track_solve-<version>.zip: the extension with the tracksolve
# package copied in, so the panel and bin/track run the same code.
set -eu

ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
BLENDER="${BLENDER:-$HOME/.cache/cap/blender/blender-5.3.0-linux-x64/blender}"
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT

cp -R "$ROOT/extensions/track_solve/." "$STAGE/"
cp -R "$ROOT/tracksolve" "$STAGE/tracksolve"
mkdir -p "$ROOT/dist"
"$BLENDER" --command extension build --source-dir "$STAGE" --output-dir "$ROOT/dist"
