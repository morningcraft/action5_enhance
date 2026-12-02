#!/usr/bin/env bash
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
zig=${ZIG:-zig}
out=${1:-"$here/qmmf_recorder_ready"}

"$zig" cc ${A5_STRIP_DEBUG:+-Wl,--strip-debug} -target aarch64-linux-gnu -O2 -Wall -Wextra -Werror \
  -fno-stack-protector "$here/qmmf_recorder_ready.c" \
  "$here/qmmf_recorder_ready_aarch64.S" -ldl -o "$out"
