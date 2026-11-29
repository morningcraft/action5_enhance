#!/bin/sh
set -eu
cd "$(dirname "$0")"
printf 'Action 5 工作台 · 0.4 技术预览\n'
printf '  1) 离线预览（模拟设备，安全）\n'
printf '  2) 连接相机（需要已 Root ADB 的 Action 5 Pro）\n'
printf '请选择 [1/2]，直接回车默认 1：'
choice=
read -r choice || true
case "${choice:-1}" in
  2) exec ./Start-Camera.command ;;
  *) exec ./Start-Offline.command ;;
esac
