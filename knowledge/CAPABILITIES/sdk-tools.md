# SDK 工具

> 本文由 Codex 补充 `a5ext` / `a5-sdk-tool/v1` 的实现细节。native capability slot 仍只是计划，不能写成已实现。

## 必须覆盖

1. `tools/a5ext` 命令：`new / build / pack / validate / sign / install / run / uninstall`（以实际实现为准）。
2. 包格式、签名、安装命名空间、健康回执、卸载；与四包清单隔离。
3. 示例 `examples/example-health` 的安装/运行/卸载证据。
4. 安全边界：显式运行、只读能力、不得写原厂服务文件、失败回退。
5. 与 [native SDK 计划](../../foundation/sdk/PLAN.md) 的关系：计划中的 slot API 尚未实现，本文只描述现有 tool SDK。
6. 未验项：任意 hook/偏移、跨固件 ABI、非示例能力。

<!-- CODEX-OWNED: 写完整正文，补源码/回执链接；把“计划”和“已实现”明确分开。 -->

参考：[SDK README](../../foundation/sdk/README.md)、[a5ext](../../tools/a5ext)、[example-health](../../examples/example-health/README.md)
