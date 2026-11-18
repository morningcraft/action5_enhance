#!/bin/sh
set -eu
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
OUTPUT=${1:-"$SCRIPT_DIR/c5_screen_capture.aarch64"}
exec "${ZIG:-zig}" cc -target aarch64-linux-musl -O2 -static -s -Wall -Wextra -Werror \
    "$SCRIPT_DIR/c5_screen_capture.c" -o "$OUTPUT"
