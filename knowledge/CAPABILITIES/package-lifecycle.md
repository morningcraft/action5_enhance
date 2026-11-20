# 包生命周期

> 本文由 Codex 补充实现细节（协议 2 manifest、事务、依赖、warm reload、恢复）。以下是 Lead 给出的结构与必须覆盖的问题，未补前不当作完整文档。

## 必须覆盖

1. **协议 2 manifest**：`schema/id/kind/version/protocol/requires/files/units/links/health` 字段与签名；四包依赖关系。
2. **安装/更新**：Workbench 计划 → 兼容性/依赖 → 文件事务 → 回读 → 启动校验 → 健康检查；哪些文件由哪个包拥有。
3. **按包回退/卸载**：依赖包处理顺序；Foundation 被依赖时如何回退；用户数据/LUT/媒体不受影响。
4. **中断恢复**：事务日志、已提交/未提交判定、避免重复安装；真实部分消费者中断的恢复边界。
5. **warm reload**：同 boot/PID/nonce/短时限；授权条件（正常空闲、双屏亮）；失败/超时回退。
6. **失败场景**：签名错误、profile 不匹配、ABI 不匹配、空间不足、服务未就绪、设备失联。
7. **证据**：M5/M6 的安装、更新、回退、卸载、中断恢复、OS 重启；单台实验机限制。

<!-- CODEX-OWNED: 写完整正文，补源码/回执链接；不要复制私有日志或密钥。 -->

参考：[ARCHITECTURE](../ARCHITECTURE.md)、[boot-systemd](../PIPELINES/boot-systemd.md)、[Workbench 协议](../../workbench/package_bridge.py)、[事务实现](../../foundation/host/file_transaction.py)
