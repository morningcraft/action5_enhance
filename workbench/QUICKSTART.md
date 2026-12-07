> **2026-12-02 CP6 双平台发布（收口中，未公开发布）**：macOS DMG 与 Android APK 共用同一份
> `web-dist` 与 `/api` 合约（contract v1）。本地产物、平台支持、SHA-256 与签名状态见
> [发布说明](../release/RELEASE_NOTES_2026-12-02.md) 与 [开源许可清单](../release/OPEN_SOURCE_LICENSE_INVENTORY_2026-12-02.md)。
> 一键校验：`node workbench/verify-release.mjs`（APK 重建后用 `--emit-manifest/--check-manifest` 更新清单）。
> DMG 与公开 APK 已使用同一前端；公开 APK 已移除不可再分发的 loader/候选 ABL（仍为 debug 签名），
> 只能内部验证，禁止公开分发。Android 端包生命周期（CP5B）尚未接完。

## 2026-12-01 自研 root 路线（待设备验收）

从启动菜单选择「连接相机 / Root 准备」（DMG 已内置 edlclient，无需另装 Python 依赖），按提示填入目标相机的八位标识。普通 USB 可先进入设备准备面板，尚无 Root 时能力包状态可以暂时不可用。将本机材料放在启动参数或 A5_IMAGES_DIR 指定的目录，网页只读展示目录和校验结果。

1. 在设备准备中显式选「自研工程路线」。默认仍是历史旧路线，确认页面当前路线后继续。
2. 自研路线只需要 `RedMagicCommon_8Gen2_devprg`（Firehose loader，大小与 SHA-256 必须匹配页面要求）。候选 ABL 不再需要用户准备：工作台在 EDL 备份后从本机 stock `abl_a`/`abl_b` 现场派生（两条指令补丁 + FV/FFS 校验和 + PH2 SHA-384；payload SHA-256 `70d12636…`）。[路线清单](../foundation/prep/manifests/self-built-engineering-2026-12-01.json)
3. 普通 USB 时先确认相机身份。独立设备验收方按既有按钮式深刷线方法进入 9008，再由工作台做备份、D1 生成与准备。900e 会显示现场处理提示，按钮不允许当作 9008 使用。
4. 写入后换回普通数据连接，页面等待 USB 和启动确认。请查看 macOS 配件授权弹窗，需要时点击允许。超时按提示重插、唤醒并重新检测，工具不会因此重复写入。
5. 展开「本次准备与启动证据」核对 D1、候选摘要、Root、服务和 cmdline。自研路线固定保留 userdata。回滚先生成并核对会话来源、分区和摘要，确认后才执行。

本段为代码使用说明，新 Workbench 路径尚待设备验收。只支持已记录 profile，候选不是官方 ABL，签名校验行为不外推其他固件。 [实施与接续](../release/WORKBENCH_ROOT_FLOW_IMPLEMENTATION.md)

> **2026-11-29 公开技术预览**：公开入口见 [README](README.md) 和 [SUPPORT_MATRIX](SUPPORT_MATRIX.md)；本文件下方为已签候选/历史说明。技术预览外层包未正式签名，真实 EDL/真机安装仍需验收。

> **2026-11-24 当前状态**：最近已签 target.5（Foundation0.5.3+三包0.5.2，test-only）已完成Phase A/影像；Phase B未授权。target.5 Workbench安装状态已修复；下一版 target.6 由Codex生成，只加入本页的USB重启提示，四包载荷不变。日常实验机仍0.4。以下SD4/SD3/rc.6条目是历史候选说明。

> **SD4候选1.1.0-rc.1**：新四包0.5.1，默认离线预览，真实入口/适配开关关闭。包/清单使用项目长期Ed25519签名，macOSDeveloperID/公证未做。最新合同在完整源码foundation/sdk/SD4_OFFLINE.md和release/SIGNING.md；下方SD3及旧候选说明按日期理解。

> **2026-11-22 SD3 开发源码说明**：当前源码界面为Workbench1.1.0-dev，构建四包0.5.0，仅完成本机fixture验收。日常设备及rc.5/rc.6候选未升级；下文旧候选说明按对应版本使用。新native流程请读[SDK运行合同](../foundation/sdk/NATIVE_RUNTIME.md)，使用明确的fixture、host-policy和操作者公钥；真实native camera入口、unit启用/目标策略与原厂回调仍待后续验收，不把开发评审包当成已验日常发行物。

> 2026-11-20：当前已验候选为rc.6，按[候选使用说明](../release/QUICKSTART.md)操作。早期review构建仅作开发参考；已Root相机前置与当前四包状态见[当前状态](../CURRENT_STATE.md)。

# Action 5 工作台 · 能力包

需要本机 Node.js 22 和 Python 3；零依赖便携版不需要。解压本地候选后，运行 workbench/Start-Offline.command。

「设备准备」页用于原厂/未 Root 相机：确认相机 → 接入深刷线 → 备份并准备工程模式 → 重启取得 Root ADB → 安装能力包。四件工程材料由用户自备，放在页面显示的 Images 目录；缺失或 SHA-256 不符会直接拒绝。浏览器显示「模拟设备」，安装、卸载、恢复只作用于新建的本地目录。关闭终端会停止工作台。

> **相机重启后未连接**：如果机身已开机但工作台显示“等待设备”，先重新插拔 USB 数据线，并在相机 USB 菜单选择“仅充电”，再点“刷新状态”。该现象在 0.4 与 0.5.3 上都可复现，不能据此判断系统未启动。

工作台默认勾选 Foundation 和 a5CLI。点击「检查安装方案」，确认计划后提交安装。照片强化和工程界面使用同批 Optional-capabilities 目录中的归档及对应 .sig 文件导入。两个文件配对，签名与本批本地验收公钥匹配。示例签名密钥仅用于本地验收，本批成品只有公钥。

选择已安装的包，点击「检查卸载方案」可以独立卸载。工程包安装后可启用机身 FactoryMode 和二次下拉调试页。CUBE、媒体及用户设置留在数据目录。中断时用页面上的恢复入口。

真实相机入口以已具备 Root ADB 的受支持机型为前提。在 macOS 上从源码候选运行 workbench/Start.command，传入 --camera 加机身八位标识，并通过 --trust-key 指定独立核对的 Ed25519 公钥。设备端入口与模块映射待实际相机验收。

## 启动时报“ADB native USB backend is required”

0.5.1 起 macOS 应用会在启动相机模式前自动检查宿主 adb 环境。如果机器上已有其他 adb server（例如其他 Android SDK、旧版 platform-tools、或你之前手动启动的 adb）占用 5037，弹窗会列出：

- 当前 ADB server 的路径与版本；
- `USB backend`（工作台需要 `NATIVE`，常见冲突值是 `LIBADBUSB`）；
- 占用 5037 的 PID 与真实 adb 进程。

点「结束并重启内置 ADB」即可结束冲突 server、用应用内置 adb 重新启动；点「继续」可能仍连接失败；点「退出」不启动工作台。若你正在使用其他 adb 工具（Android Studio 等），先保存工作再结束，或选择继续后自行处理。

