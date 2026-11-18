#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
folder=$(mktemp -d "${TMPDIR:-/tmp}/a5-workbench-preview.XXXXXXXX")
python3 -B tools/lifecycle.py --fixture "$folder/camera" init >/dev/null
node workbench/local-server.mjs --fixture "$folder/camera" --imports "$folder/imports" \
  --trust-key workbench/review-public.pem >"$folder/server.out" &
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
open "$url"
wait "$pid"
