# target.8 / Foundation compat 暂停记录

日期：2026-11-29。当前优先级切换到 **解锁 + 安装一站式 Web 工作台**；target.8 暂停，不合并 main、不构建、不签名、不上机。

## 进度快照

- 分支：`spike/foundation-python-compat`
- 提交：`32cc52b`（`fix(compat): complete runtime ownership and isolated fixture integration`）
- 本地标签：`checkpoint-target8-compat-20261129`
- main：仍 `fb3ddb2`；target.8 候选目录不存在
- DSH 离线复核：**通过**
  - 完整主测试 **414 发现 / 400 通过 / 14 条件跳过**
  - CLI 34、知识库 24 页/185 链接
  - 旧 204 候选摘要不变；无 target.8；`build-candidate` 显式拒绝 target.8
  - 复核：`action5/notes/evidence/2026-11-29_foundation_compat_complete_review/RESULT.md`
- 目标只读 compat/worker：目标 Linux/aarch64/Python 3.10.13 上通过（更早的独立只读验证）
  - 复核：`action5/notes/evidence/2026-11-29_foundation_compat_target_spike/RESULT.md`

## 未完成/恢复条件

1. target helper 的 stock 父目录/UDC 只读探测兼容仍未合并；真实 target Phase B 仍可能被维护锁/UDC 权限拒绝。
2. target.8 新 layout/helper 未做真实安装、Phase A、Phase B；target.8 构建门保持关闭。
3. 恢复前先完成 Web 工作台的稳定安装/恢复闭环；target.8 不阻塞公开发布。
4. 恢复 target.8 时需重新确认：target helper 兼容、target.8 test-only 构建授权、Phase A/Phase B 验收。

## 当前优先

`release/PUBLIC_WORKBENCH_PLAN.md`：0.4 稳定线的解锁/安装一站式 Web 工作台；以技术预览、可恢复、可诊断为主，不混入 target.8/Phase B。
