#!/bin/sh
# Build the example native capability for the supported A5 target.
# Usage: ZIG=/path/to/zig ./build.sh [output-dir]
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
zig=${ZIG:-zig}
out=${1:-"$here/build"}
mkdir -p "$out"
"$zig" cc -target aarch64-linux-gnu -shared -fPIC -O2 -g0 -Wl,--strip-debug -mbranch-protection=standard -Wall -Wextra \
    -I"$here/../../include" \
    "$here/src/example_slot.c" \
    -o "$out/liba5_cap_example.so"
printf '%s\n' "$out/liba5_cap_example.so"
