#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
A5_RELEASE_ARGS=""
if [ -f dist/workbench-acceptance/build.json.sig ]; then A5_RELEASE_ARGS="--release-key workbench/release-public.pem"; fi
folder=$(mktemp -d "${TMPDIR:-/tmp}/a5-workbench-preview.XXXXXXXX")
python3 -B tools/lifecycle.py --fixture "$folder/camera" init >/dev/null
node workbench/local-server.mjs --fixture "$folder/camera" --imports "$folder/imports" \
  --bundles dist/workbench-acceptance --trust-key workbench/review-public.pem --trust-key workbench/capability-release-public.pem \
  --public $A5_RELEASE_ARGS --label "0.5.2.1 技术预览 · 模拟设备" >"$folder/server.out" &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT INT TERM
round=0
while [ ! -s "$folder/server.out" ] && kill -0 "$pid" 2>/dev/null && [ "$round" -lt 50 ]; do
  sleep .1
  round=$((round+1))
done
url=$(head -1 "$folder/server.out")
case "$url" in http://127.0.0.1:*/) ;;
*) echo "工作台未能启动。" >&2; exit 1 ;;
esac
printf '%s\n' "$url"
if [ "${A5_NO_OPEN:-0}" != "1" ]; then open "$url"; fi
wait "$pid"
