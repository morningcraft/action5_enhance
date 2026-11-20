# DJI Action 5 Pro 知识库

本库以已在一台 Action 5 Pro 验收的协议 2 四包为基线。适用 profile 为 `ac204-b4deabe-5.15.123-ab602`。设备入口是已经具备 Root ADB 的兼容相机。初始准备和原厂维护由设备所有者处理。

| 查阅内容 | 入口 |
| --- | --- |
| 服务、包关系和安装生命周期 | [架构](ARCHITECTURE.md) |
| 传感器到照片、取景和落盘 | [照片](PIPELINES/camera-photo.md) · [取景](PIPELINES/camera-preview.md) · [媒体写入](PIPELINES/media-write.md) |
| 启动、供电保温和设备前置条件 | [启动](PIPELINES/boot-systemd.md) · [电源与热](PIPELINES/power-thermal.md) · [连接前置](PIPELINES/edl-root.md) |
| 各项能力 | [照片 LUT](CAPABILITIES/photo-lut.md) · [实时 LUT](CAPABILITIES/liveview-lut.md) · [2x 与裁切](CAPABILITIES/photo-2x-crop.md) · [JPEG+RAW](CAPABILITIES/jpeg-raw.md) · [LUT 目录](CAPABILITIES/lut-catalog.md) |
| 包与 SDK | [包生命周期](CAPABILITIES/package-lifecycle.md) · [SDK 工具](CAPABILITIES/sdk-tools.md) · [工程界面](CAPABILITIES/engineering-ui.md) · [a5CLI](CAPABILITIES/a5CLI.md) |
| 扩写分工与进度 | [扩写计划](EXPANSION_PLAN.md) |
| 本地开发 | [SDK 快速开始](../foundation/sdk/README.md) |
| 证据、已排除路径与操作边界 | [验收摘要](EVIDENCE/README.md) · [已排除路径](DEAD_ENDS.md) · [设备保护](SAFETY.md) · [术语](GLOSSARY.md) |

证据标记为「源码」「离线」「同机」「跨机」。同机表示作品在指定 profile 的一台实验机上实际运行。每条新结论应附版本、场景、期望与结果，便于后续独立复核。跨机用户自服务仍待验收。

## 当前扩写状态

- Lead 已扩写：架构、照片/取景/媒体写入/启动/电源热/EDL 管线、照片 LUT/取景 LUT/2x/JPEG+RAW/LUT 目录。
- Codex 待补：包生命周期、SDK 工具、a5CLI、工程界面、EVIDENCE 的 rc.6/EDL/便携边界，以及架构/管线中的实现细节复核。
- 文档中的 `<!-- CODEX-SUPPLEMENT -->` 表示待补；`<!-- CODEX-OWNED -->` 表示整篇由 Codex 补。
