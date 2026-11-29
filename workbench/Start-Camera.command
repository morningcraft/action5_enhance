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
exec node workbench/local-server.mjs --camera "$camera_id" \
  --bundles dist/workbench-acceptance \
  --trust-key workbench/release-public.pem \
  --public $A5_RELEASE_ARGS --label "0.4 技术预览 · 2026-11-29"
