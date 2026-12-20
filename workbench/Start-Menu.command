#!/bin/sh
set -eu
cd "$(dirname "$0")"
printf 'Action 5 工作台 · 0.5.2.1 技术预览\n'
printf '  1) 离线预览（模拟设备，安全）\n'
printf '  2) 连接相机 / Root 准备（普通 USB 也可开始）\n'
printf '请选择 [1/2]，直接回车默认 1：'
choice=
read -r choice || true
case "${choice:-1}" in
  2) exec ./Start-Camera.command ;;
  *) exec ./Start-Offline.command ;;
esac
