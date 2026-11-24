# PHASE B TARGET RUNTIME BLOCKER / CODEX TASK

2026-11-24。target.6 Phase A安装冒烟已通过；Phase B真机尚未启动。

## 结论

Phase B在target.6/target.7尝试中先后被以下真实目标兼容问题阻塞，最后一个不是签名/策略问题：

1. target.6只读探测把 `/sys/kernel/config/usb_gadget/g1/UDC` 的 `root:adb 0660` 组写位误判；同时 `/data/local` 0775、`/usr/lib/systemd/system` 0777 被父目录检查拒绝。
2. 目标 `/usr/bin/python3` 是3.10.13最小构建，`lib-dynload` 缺 `fcntl`、`mmap`、`resource`。Foundation 0.5.3 的 `preview_session`、`capability_slots`、`capability_broker`、`capability_worker` 依赖这些扩展；helper在START前失败，**没有session、没有marker**。

target.6已签不改；本地未交付的target.7 WIP修复了探测/父目录/fcntl flock，但仍缺 `mmap`/`resource`，因此不是可用候选，已删除。

## 当前代码分支

- 主分支：target.6基线 `c5c4adf` + 本文档；target.6候选保持封存。
- WIP分支：`wip/phase-b-target-runtime`（target.7探测/fcntl/journal/runtime parent修复，未完成，不可发布/不可上机）。

## Codex任务

在**新Foundation版本/target.8**中解决目标运行时，不要只改探测字符串：

- 方案A：随候选/target提供与目标Python 3.10.13 ABI兼容的 `mmap`/`resource`/`fcntl`扩展或完整Python运行时，绑定profile/架构/glibc；安装/升级/回滚/卸载、签名与路径均受控；不改系统Python。
- 方案B：重写Foundation Phase B runtime，避免这些扩展：
  - 共享内存传输替代`mmap`；
  - `resource.setrlimit`用ctypes libc或目标受控限制；
  - `fcntl.flock`有安全fallback；
  - `preview_session`/broker/worker/tests适配target Python 3.10。
- 保留：精确cohort、签名、单slot、生产OFF、300s、operator/boot/nonce、原子锁、cleanup、fail-closed。
- 验收：目标Python导入所需模块；helper START；10–20s preview session；实际屏幕marker；stop/expire/disconnect/SIGTERM clean；无preview/native/pending残留；target.6 Phase A不重做全影像矩阵，先做安装/回滚冒烟。
- 不连接/不安装，直到新候选离线复核通过；target.6/5已签不改。

## DSH证据

`../action_reverse/action5/notes/evidence/2026-11-24_target6_phaseA_phaseB_attempt/RESULT.md`
