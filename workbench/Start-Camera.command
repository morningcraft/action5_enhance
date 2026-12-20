#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
A5_RELEASE_ARGS=""
if [ -f dist/workbench-acceptance/build.json.sig ]; then A5_RELEASE_ARGS="--release-key workbench/release-public.pem"; fi
printf '请输入相机的八位机身标识（USB 产品名中的后八位）\n'
read -r camera_id
case "$camera_id" in
  [0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f]) ;;
  *) echo '相机标识应为八位十六进制字符。' >&2; exit 2 ;;
esac
out=$(mktemp "${TMPDIR:-/tmp}/a5-workbench-camera.XXXXXXXX")
node workbench/local-server.mjs --camera "$camera_id" \
  --bundles dist/workbench-acceptance \
  --trust-key workbench/release-public.pem --trust-key workbench/capability-release-public.pem \
  --public $A5_RELEASE_ARGS --label "0.5.2.1 技术预览 · 2026-12-20" >"$out" 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true; rm -f "$out"' EXIT INT TERM
round=0
url=
while [ "$round" -lt 100 ]; do
  url=$(grep -m1 '^http://127\.0\.0\.1:[0-9][0-9]*/$' "$out" 2>/dev/null || true)
  [ -n "$url" ] && break
  kill -0 "$pid" 2>/dev/null || break
  sleep .1
  round=$((round+1))
done
if [ -z "$url" ]; then
  echo '工作台未能启动：' >&2
  tail -20 "$out" >&2
  exit 1
fi
printf '%s\n' "$url"
if [ "${A5_NO_OPEN:-0}" != "1" ]; then open "$url"; fi
wait "$pid"
