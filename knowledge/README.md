# DJI Action 5 Pro 知识库

本库以已在一台 Action 5 Pro 验收的协议 2 四包为基线。适用 profile 为 `ac204-b4deabe-5.15.123-ab602`。设备入口可以是已经具备 Root ADB 的兼容相机；原厂/未 Root 相机可由 Workbench「设备准备」页在设备所有者授权、自备材料的前提下进入工程 Root ADB。原厂维护仍由设备所有者负责。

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
- Codex已补：包生命周期/工具SDK/a5CLI/工程界面、EVIDENCE E01–E13，以及架构/管线中的源码范围复核。具体检查结果见扩写计划末尾；不把rc.6离线结果升级成真机结论。
- 补充完成处保留REVIEWED-BY-CODEX日期；源代码/离线/同机/计划分别标注。原始同机日志不随知识库公开，代码引用不充当新的硬件测量。

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**当前实现/计划边界**：四包安装生命周期实机基线为rc.5；rc.6设备准备/零依赖包装为离线；native slots属于计划。本文导航复核不代表今日重新访问相机。

## 阅读顺序与范围

1. 先读架构，再按照片/取景/媒体写入理解数据所有权，最后查各能力的状态门与失败分支。
2. 开发显式诊断工具看工具SDK；四包生命周期和未来native slots是不同接入面，不能把设计预算当作已实现ABI。
3. rc.6的EDL准备会写指定引导/数据分区，和已Root设备上的四包文件更新分开理解；新后端及便携包装未做真机准备验收。

不收录原厂可执行文件、loader/工程镜像、用户CUBE/照片、私钥及原始设备日志。读者可核对源码和离线用例；同机行是脱敏摘要，不声称提供了可公开下载的原始实验材料。

## 如何引用结论

引用时带文档日期、profile、代码调用域及证据等级；源码支持不等于新硬件场景已验。跨机、跨固件、长时功耗和完整故障恢复都需要独立判据。

入口、计划与已实现接口发生差异时先查当前源码和签名候选清单，保留明确的未验证项，不用删除旧记录来假装一直正确。
