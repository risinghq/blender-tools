#!/bin/sh
# Install Blender 5.3.0 for Linux into ~/.cache/cap/blender/ when it is absent,
# and print the path of its binary.
set -eu

DIR="$HOME/.cache/cap/blender"
BIN="$DIR/blender-5.3.0-linux-x64/blender"
URL="https://download.blender.org/release/Blender5.3/blender-5.3.0-linux-x64.tar.xz"
SHA="dacb8264197a3f7fda6001285a5a506fc97ee943881261c2c3bd63c882f22e05"

if [ -x "$BIN" ]; then
    echo "$BIN"
    exit 0
fi

mkdir -p "$DIR"
cd "$DIR"
curl -fsSLo blender.tar.xz "$URL"
echo "$SHA  blender.tar.xz" | sha256sum -c -
tar -xf blender.tar.xz
rm blender.tar.xz
echo "$BIN"
