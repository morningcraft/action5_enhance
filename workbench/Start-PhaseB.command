#!/bin/sh
set -eu
if [ "$#" -ne 0 ] || [ ! -t 0 ]; then
  echo 'Phase B 只接受当前终端中的操作者交互；不接受启动参数。' >&2
  exit 2
fi
cd "$(dirname "$0")/.."
echo 'TARGET TEST / NOT FOR PUBLICATION'
echo '仅打开独立 Phase B 控制器；不会进入 Phase A，也不会自动启用会话。'
printf '输入 target.5/target.6 候选目录：'
IFS= read -r phase_b_candidate
printf '输入独立可信公钥文件路径（不能是候选自带公钥）：'
IFS= read -r phase_b_public_key
exec python3 -I -B workbench/phase_b_controller.py --candidate "$phase_b_candidate" --trusted-key "$phase_b_public_key"
