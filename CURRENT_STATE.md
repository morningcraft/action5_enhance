# Action 5 Enhance 当前状态

2026-11-19。工程从已具备 Root ADB 的兼容设备这一发布前置条件出发。M0–M1 已验独立本地源码、可重建候选包和离线生命周期。随后在 FF23 已 Root 实验机完成默认组合实机验收，rc.27 在试验后已恢复。

## M5 本地候选已封存

Workbench 1.0.0-rc.1 已封存于 dist/m5/Action5-1.0.0-rc.1，候选代码提交 15b4116。源码复建匹配四包实机基线，59 项测试、最终成品浏览器安装／主动回退、8 项拒绝路径、DMG 只读启动和递归资源扫描通过。四包目标版本与安装载荷沿用已验基线，主机侧新增签名总清单、默认包签名校验、成品递归资源清点、源码包与第三方记录。按包回退支持撤销首装、更新和卸载，其他包和设置保留。

[M5 验收回执](/Users/raven/dev/action_reverse/action5/notes/evidence/2026-11-19_m5_local_release/RESULT.md) · [候选使用说明](release/README.md) · [源码重建](REPRODUCE.md) · [第三方清单](THIRD_PARTY.md) · [公开前权利复核](RIGHTS_REVIEW.md)

## M4 知识库与 SDK 已同机通过

2026-11-19。知识库 21 份 Markdown、75 个本地引用和结构图通过。SDK 采用显式运行的独立命令包，example-health 从开发、构建、签名、本地模拟走到已 Root 实验机真机安装、运行与卸载。四个日常包和服务均沿用 M3 真机验过的版本，清单、状态字节、四个相机进程世代、50 份用户 LUT 与 192 个媒体条目一致。原生第三方 hook 与 Workbench SDK 图形导入仍独立设计。

[知识库](knowledge/README.md) · [SDK](foundation/sdk/README.md) · [验收记录](/Users/raven/dev/action_reverse/action5/notes/evidence/2026-11-19_m4_sdk_camera/RESULT.md)

## M3 本地流程通过

2026-11-19。devtools-ui 0.4.0 已独立构建，Foundation 0.4.2 和 photo-enhance 0.4.1 提供共用工程 GUI 入口。八种离线组合、模拟 native GUI 事件、签名导入与安装前复验、依赖升级、单包卸载、操作中断恢复、390px 窗口均已通过。从解压后的 Workbench ZIP 再跑完整浏览器流程。

FF23 本轮未发设备命令，仍使用下方 M2 日常版。下一次真机验收应覆盖工程包开启与关闭，以及与两屏和照片包共存时的应用和撤回。

[本地验收](/Users/raven/dev/action_reverse/action5/notes/evidence/2026-11-19_workbench_devtools_local/RESULT.md)

## M2 已实机通过并留机

2026-11-18 晚，FF23 当前运行 Foundation 0.4.1、a5CLI 0.4.0、photo-enhance 0.4.0。空 LUT、整机重启、用户 CUBE、双屏约 30 fps、后屏快切、2x、1:1、2.39:1、JPEG+RAW 及照片包独立卸载已通过。同机重新安装后迁回原有 19 个 LUT 及大师-梅 60%，实拍核对通过。rc.27 完整隔离备份和可重用恢复记录保留。下一阶段为 devtools-ui 与 Workbench。

[实机验收](/Users/raven/dev/action_reverse/action5/notes/evidence/2026-11-18_photo_enhance_acceptance/RESULT.md)

## 第一阶段参考

- Foundation 安装了事务验证所需的启动逻辑和共用的按需 GUI 诊断。启用清单、a5CLI 文件和服务定义参与同一文件事务。缺依赖和中断可离线重现。
- 包内 a5CLI 保留已有命令。双屏响应不依赖照片包，照片专属状态字段允许为空。
- M2 的第一项是照片包和零内置 LUT 目录的纵向闭环。该阶段需要按照片路径保留并回归原有 QMMF ready、守护、布局同步和用户资产状态。
- 已验真机原厂管线起点、Foundation+a5CLI 安装、整机重启加载、双屏实时诊断、双屏实屏截图、普通 JPEG、卸载回原厂管线、恢复 rc.27。
- 真实重启改变两处 overlay 目录 inode。跨启动隔离记录已改用目录内容校验，模拟新 inode 回归通过。本轮按隔离前设置、资源、原清单、51 条文件校验与旧事务回执安全恢复。
- 恢复时对 rc.27 五条已过时的内置 LUT 校验值进行对账。正式签名、通用设备入口与分发依赖权利单列。[实机回执](/Users/raven/dev/action_reverse/action5/notes/evidence/2026-11-18_foundation_camera_acceptance/RESULT.md)
