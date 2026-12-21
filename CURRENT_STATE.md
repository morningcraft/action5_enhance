# CURRENT_STATE

## 教程 final + WebP（2026-12-20）

两个系统路线、深刷线取电池→9008→装回电池、Android 两次 QUSB 授权与回原厂入口已根据真机交互修订；全站 34 张图转 WebP q80（6.79→1.77MB），?v=10，Cloudflare 40 文件+index；公网验证通过。见 [docs/tutorial](docs/tutorial/index.html) 与 CHANGELOG 顶部。

## 0.5.2.1 macOS 热修已发布（2026-12-20）

修复 macOS WKWebView 缺 WKUIDelegate 导致 `window.confirm()` 返回 false、解锁按钮无响应；并修复 fresh 9008 错误显示 verify-boot 400。独立子 Agent 审计无 blocker，审计发现的过期测试/初始按钮重显/初始模式/确认框取消映射已修。macOS DMG `5f872328…`（107,605,048 B，ad-hoc 未公证），web `336ef5e0…`；smoke/root browser PASS，verify-release macos-only pass=12 warn=2 fail=0。仅重发 macOS，Android 0.5.2 保持最新。证据 release/evidence/2026-12-20_workbench_0.5.2.1/，[0.5.2.1 发布说明](release/RELEASE_NOTES_0.5.2.1_2026-12-20.md)。

## 0.5.1 已发布（2026-12-08）

修复 Android 全新 Root 后首次安装扩展失败（foundation 免签边界、0.4.1 缺 capability 公钥）；构建链按独立审计加固；全量卸载四包的 GUI 健康门修复；macOS 新增宿主 ADB 冲突预检。APK `90297a8f…`（2,113,520 B，v3.2 hybrid 正式签名：EC P-384 + ML-DSA-65）/ DMG `4a41737d…`；共享前端已做界面优化轮（设备状态/扩展包提示分流、检查更新只显示真实更新、工程界面开关内联、文案与状态修复），web `e4e19876…`；JVM 245、macOS smoke + verify **22 pass/3 warn/0 fail** 通过。签名密钥备份在 `/Users/raven/dev/backups/action5_enhance/keys-2026-12-08/`（见 [签名说明](release/ANDROID_SIGNING.md)）。已发布：[GitHub Release v0.5.1](https://github.com/morningcraft/action5_enhance/releases/tag/v0.5.1)，raw fallback 已更新。发布策略（2026-12-08）：保留 Firehose loader；macOS 保持 ad-hoc、暂不公证。Cloudflare R2 已上传 0.5.1 APK/DMG/SHA256SUMS（download.morningcraft.cc/action_enhance/）。Android 小米 14（Android 17）真机已完成 hybrid 安装、云目录与四包全量生命周期测试（证据 `action5/notes/evidence/2026-12-08_android17_hybrid_package_test/RESULT.md`）。

## 0.5.0（2026-12-07）

GitHub 在线能力包目录：Release catalog + raw fallback；Android/macOS 已接入，在线目录只含 photo-enhance/devtools-ui。a5CLI 继续 0.4.0（旧 release 私钥缺失）。详见 [发布说明](release/RELEASE_NOTES_0.5.0_2026-12-07.md)。

## 0.4.1 已发布（2026-12-03）

公开 Release v0.4.1：https://github.com/morningcraft/action5_enhance/releases/tag/v0.4.1。Android/macOS 三层验收通过，前屏/QS 正常；详见 [收口](release/CLOSEOUT_0.4.1_2026-12-03.md) 与 [发布说明](release/RELEASE_NOTES_0.4.1_2026-12-03.md)。

# Action 5 Enhance 当前状态

## 2026-12-01 真机验收反馈修复（代码）

纳入 DSH 实机对照的 stdin 去 `-x` 修正；dispatch stdout 隔离、单 JSON 回执、写后状态故障警告、严格回读证明和 restore 写前防重已补齐。Node 记录退出／输出／请求失败诊断，页面支持只读过期会话恢复并展示错误，写入不自动重试。 [实施记录](release/WORKBENCH_ROOT_FLOW_IMPLEMENTATION.md)

此前设备会话已验证实际 stock→自研 Root 写入和 Root／cmdline／服务；原有 UI 400／403 尚待用当前修复版重新验收，真实回滚及第二台仍待独立设备会话。本次只改代码与离线测试。

## 2026-12-01 自研 root 路线工作台（代码与离线验收）

分支 `feat/workbench-root-flow-20261201` 基于 `fc6819a`。已实现计划工作包 1–5 和文档 8，旧路线保持默认，新路线显式选择，固定候选 ABL 和 loader，从本机会话备份生成 D1，失败恢复 devinfo 与 ABL，严格校验 Root／cmdline／四服务。USB 状态区分 9008、900e、普通 USB、ADB、fastboot、未连接和其他设备，网页有材料、D1 与启动证据。Root 前能力包状态不可读也能完成准备流程。

本轮只有代码、合成材料、fixture 与浏览器测试；实际实验机和第二台设备的操作、冷启动与回滚属于独立验收工作包 6–7。没有生成新发行件。 [实施与接续](release/WORKBENCH_ROOT_FLOW_IMPLEMENTATION.md)

## 2026-11-30 DSH 复核 R1／R2 修复（离线）

同一修复分支补齐双槽 ABL 失败回滚，覆盖部分写入和读回失败；去掉 B 活跃槽假设，回滚不完整则保留 loader。启动检查与修复脚本均改为 stdin 传送，实际主机子进程已验证完整大载荷。DSH 真机执行、devinfo 合同与 R4 继续按原分工验收。 [实施说明](release/WORKBENCH_EDL_SAFE_FLOW_IMPLEMENTATION.md)

## 2026-11-29 Workbench EDL 安全流程修复（离线）

在独立分支 `fix/workbench-edl-safe-flow` 实现默认保留 userdata、双路径材料检查、已装扩展保护、120 秒启动确认、固定范围的原厂启动修复和两步恢复计划。会话回滚与原厂恢复明确区分，恢复确认绑定展示过的来源摘要。虚拟 Firehose 与浏览器覆盖成功、超时和修复。devinfo 设备字段合同缺失，当前采用严格校验的用户文件 fallback。

此轮由 Codex 离线实现，没有连接相机或生成发行件。11 月 29 日 DSH 的 EDL 后卡 logo 已修复并重装四包，photo-enhance 0.4.2 在独立修复分支验收；历史下方的“真实 EDL 未做”仅适用于此前版本。设备状态以 DSH 实机回执为准。 [实施与验收交接](release/WORKBENCH_EDL_SAFE_FLOW_IMPLEMENTATION.md)

## 2026-11-29 当前优先（应用框架兼容暂停 / 解锁工具与安装工作台）

- **2026-11-29 工作台技术预览**：公开入口/0.4 四包/诊断/随包可选包已接；fixture 安装/回退/卸载通过；预览包 `dist/workbench-public-preview-2026-11-29.zip`。真机同 boot 安装/卸载/重装/回退已验；冷重启后 USB 未自动枚举，需现场重插/唤醒；真实 EDL 未做。
- 应用框架兼容已保存：分支 `spike/foundation-python-compat` @`32cc52b`，标签 `2026-11-29-app-framework-compat`；离线复核通过，但 target helper 权限/目标验收未完成，构建门继续关闭。
- 当前暂停应用框架兼容，优先 **0.4 稳定线解锁 + 安装一站式 Web 工作台**：[工作台计划](release/PUBLIC_WORKBENCH_PLAN.md)。
- 日常相机基线仍为 0.4.2/0.4.0/0.4.1/0.4.0；未发布。

## 2026-11-24 最新状态（Phase B阻塞）

- 日常相机仍 **0.4.2/0.4.0/0.4.1/0.4.0**；target.6候选已封存。
- target.6 **Phase A安装冒烟通过**：0.5.3安装、双屏/health/camera正常，无新增媒体，回滚0.4。
- target.6 **Phase B真机未启动**：目标Python 3.10.13最小构建缺 `mmap`/`resource`/`fcntl`；target.6探测另有UDC/parent误判。target.7 WIP已修探测/锁但未解决缺失扩展，**未交付**。
- 需要新 Foundation 解决应用框架兼容运行时。[阻塞与Codex任务](release/PHASE_B_TARGET_RUNTIME_BLOCKER.md)
- 证据：[Phase A/Phase B尝试](../action_reverse/action5/notes/evidence/2026-11-24_target6_phaseA_phaseB_attempt/RESULT.md)

## Target-test模式（2026-11-22，仅准备）

新增独立`--target-test`，目标1.1.0-target.1/local-target-test/publishable:false；adapters保持disabled/hardware未验。入口先离线预览，实验机/备份/四包0.5.1写入范围确认→ID→只读展示→复核ID，才进入计划页，不自动应用。PhaseA禁native/EDL/工程与局部卸载，仅整组0.5.1迁移或M6回退。签名策略绑定根清单/Workbench配置/默认包marker三处，缺配置不得降级成普通入口。

本地模式310发现/296通过/14便携条件跳过，CLI34；无设备连接。新target候选成品签名、Source/回滚回执另见研究仓target-test证据。rc.1/旧包及0.5.1载荷保持原字节，PhaseA真机仍由用户后续授权操作者/DSH执行。


## 2026-11-22 SD4离线与新签名候选

当前源码四包0.5.1、Workbench候选目标1.1.0-rc.1；适配器/页面模型/preview-marker离线基础已实现。长期项目Ed25519身份已创建，公开身份在release/keys，私钥仓外受限存储。候选已绑定完整源码快照与原M6四包回滚包；正式签名不代表目标运行已验。新基线release/native-sdk-baseline-0.5.1.json；旧0.5.0与日常0.4/rc.5/rc.6不变。

实验机不动，真实入口及adapter策略关闭；默认应用只进离线预览。完整边界见[SD4合同](foundation/sdk/SD4_OFFLINE.md)。候选最终签名/资源/Source重建与回滚回执以研究仓SD4证据为准，不能把旧阶段“待SD4接口”当最新代码状态。


文档更新于2026-11-22；实测截止2026-11-19。本次未操作设备。**M0–M6 安装生命周期已按记录范围完成；当前本地候选 Workbench 1.0.0-rc.6 增加了设备准备（EDL）后端/UI 与零依赖便携包装，均未做真机 EDL 验收。尚未公开发布。**

## 2026-11-22 SD3 开发源码（仅离线）

SD3已实现：新四包均0.5.0、Workbench1.1.0-dev、独立native账本与签名/公钥/安装/启动/更新/回退/卸载/恢复事务、SDK状态/日志。主271发现/257通过/14便携环境跳过，CLI34；旧四包浏览器及新native源码/独立Workbench成品浏览器通过。新基线见[SDK重建摘要](release/native-sdk-baseline.json)，操作见[运行时合同](foundation/sdk/NATIVE_RUNTIME.md)。

**下方日常设备与冻结候选基线不变**：源码构建0.5不能称为设备已升级。真实native camera入口/回调、GUI桥、目标Linux策略/libcrypto/预算未验；不发布，不改旧rc.5/rc.6。新候选与源码快照待Lead统一重建。SD2历史段保留为当时状态，以本节为最新。

## 已验基线

| 组件 | 版本 |
| --- | --- |
| Foundation | 0.4.2 |
| a5CLI | 0.4.0 |
| photo-enhance | 0.4.1 |
| devtools-ui | 0.4.0 |

四包归档保持实机/M5基线；M6增加安装器短时启动上下文和恢复校验，最终连续事务零次QS。66项本地、源码复建、成品浏览器、签名/资源扫描、最终八项事务和真实部分消费者中断恢复通过；完整OS重启清掉临时适配，关开机及1x2x实拍通过。用户91%关机接线确认充电动画/电量。

最后确认四包留机，工程0、1x、大师-梅60%，Root保留。原50LUT、192媒体和设置已核对，仅新增0089–0091；派生LUT目录的inode/检查缓存签名随重挂载更新，逻辑条目和资源内容一致。最后用户要求保持关机充电；这不是今日实时读回，不为取日志重新唤醒。

[完整回执](../action_reverse/action5/notes/evidence/2026-11-19_m6_warm_reload/RESULT.md) · [最终汇总](../action_reverse/action5/notes/evidence/2026-11-19_m6_warm_reload/48-final-acceptance.json) · [当前本地候选目录](dist/m6/Action5-1.0.0-rc.6)

## 各阶段结果

M0–M1独立仓/默认组合、M2照片包、M3工程包/Workbench、M4知识库/SDK示例、M5本地分发候选、M6最终同机生命周期均已有回执。[完整阶段表](../action_reverse/action5/CURRENT_STATE.md)。M5 rc.1 封存参考；M6 rc.5 是安装生命周期验收基线，当前本地候选为 rc.6。SDK采用显式运行的独立工具包，example-health已实机安装、运行和卸载；不把它写成任意原生Hook接口已稳定。

## 2026-11-20 本机新增（未做真机验收）

| 项 | 内容 | 证据 |
| --- | --- | --- |
| 设备准备后端 | `foundation/prep/`：普通 USB/9008 发现、GPT 校验、双读备份、空写自检、写入回读、按 session 恢复、状态机、JSON CLI | 147 项离线测试；虚拟 Firehose/GPT 会话 |
| Workbench 设备准备页 | 确认相机 → 备份并准备工程模式 → 恢复原厂引导；材料目录/SHA-256、依赖探测、双击确认；服务端新增 `/api/prepare*` | fixture/portable 冒烟；未接真相机 |
| 零依赖便携 | 内置 Node 22 / Python 3.12 / adb / libusb / pyusb / edlclient；标准宿主版不再唯一入口 | `dist/portable/1.0.0-rc.6`；sanitized PATH 冒烟通过，prep 依赖探测 true |
| 候选 | rc.6 标准 ZIP/DMG + Portable ZIP/DMG；四包载荷未变 | `dist/m6/Action5-1.0.0-rc.6`；26 件工件签名/资源扫描通过 |
| SDK 改造计划 | 原生 capability slot SDK（受控插槽、示例、安全边界） | [foundation/sdk/PLAN.md](foundation/sdk/PLAN.md) |

- 全部测试：206 项通过（含 147 项 prep、portable 27 项需 runtime 环境；不含真实 EDL/相机）。
- rc.6 源码已本地提交为 `a80b643`（前置 `21661ed` Codex M6 基线、`d64a560` rc.6 文档）；无远端，尚未做正式签名/公开发布。
- 设备侧 EDL 未跑过一次真机 9008 会话；没有用相机验证解锁、恢复或材料校验。相机状态仍以 11/19 最后读回为准，本文不声称今日设备状态。

## 证据边界与后续

- 单台兼容 profile；标准版仍要求宿主 Node/Python/ADB，零依赖便携版仅 arm64 macOS；不外推跨机/跨固件/Windows/Linux。
- 没有测试硬断电、完整充电曲线或重新进行rc.27主观色彩对照；满电黑屏与电量/插线时序的唯一因果未证。
- 公开前仍需逐组件 ABI/GPL 组合许可、正式签名身份与保管、源码历史实验范围审查、用户独立复刻；EDL 与便携候选都需要真机验收。源码中仍有本地 rc.27 隔离/恢复测试，工作台对外只承诺协议2。
- 本地源码与新增 EDL/便携代码已提交（`a80b643`），无远端；rc.6 候选已按该提交重建并签名。正式发布前需创建干净历史/远端并重做正式签名。
- 视频热稳/异构研发与美颜不由M6验收覆盖；不自动开启新里程碑或发布。

[开始使用](release/QUICKSTART.md) · [重建](REPRODUCE.md) · [公开前复核](RIGHTS_REVIEW.md) · [旧状态归档](../action_reverse/notes/status_history/2026-11-20_关键入口同步前快照.md)


## 2026-11-20 SD2 native slots（离线）

在DSH SD1 `913449d`上新增原生包签名/manifest校验、独立受限worker、五类入口、预算/熔断、状态/有界日志，以及Foundation自有C转发/broker。`a5ext`支持new/build/pack/validate/sign/verify/plan，native安装暂拒绝；没有改变现有四包的版本/载荷/启动或已签候选，也没有访问设备。

完整合同及限制见[SD2运行时](foundation/sdk/NATIVE_RUNTIME.md)；[实施进度](foundation/sdk/PLAN.md#12-sd2-当前进度2026-11-20)。SD3需制作新Foundation 0.5载荷并接安装事务/信任锚/Workbench、处理旧tool依赖。实际管线适配器/GUI页面桥、目标Linux策略/libcrypto/预算与取景示例待后续验收。源码快照没有重建，rc.5/rc.6不包含SD2。

SD2验证：主244项发现/230通过/14便携条件跳过，CLI34通过；新增34项native用例，知识库24页/181链接；四包源码重建逐归档一致，70份冻结文件摘要未变。详见[回执](../action_reverse/action5/notes/evidence/2026-11-20_sdk_sd2/RESULT.md)。


## SD4最终候选回执（2026-11-22）

`dist/sd4/Action5-1.1.0-rc.1`已生成并以长期项目身份正式签名，key_id `a3c603a148bff6a7`。32件工件/685项递归内容扫描和独立公钥验签通过，15项负向拒绝通过（深度测试使用独立临时身份，未用项目私钥签篡改数据）。SourceZip冻结`4412b554e018aa42dda1ba895b1663c912e3ee5a`，另目录从源码重建四包逐归档相同。

主298发现/284通过/14便携条件跳过、CLI34通过；签名成品Workbench默认包验签及native浏览器流程通过。从候选源码执行旧0.4→新0.5.1→真实宿主worker示例安装/按包回退/卸载→四包降级中断恢复→精确旧账本还原，模拟LUT/设置/媒体保持。

未操作实验机、未公开发布；macOS DeveloperID/公证和所有目标环境/真实界面/影像预算仍未验，adapter gate/真机入口关闭。当前状态后补文档不改已签SourceZip冻结提交。[完整回执](../action_reverse/action5/notes/evidence/2026-11-22_sdk_sd4_offline/RESULT.md)。


## Target-test候选完成（2026-11-22）

已生成`dist/target-test/Action5-1.1.0-target.1`，Source冻结240233adce535787388bc87c9b50df4d17b1ab3d。local-target-test/publishable:false/PhaseA/adapters disabled，项目长期身份签名；32件/706项内容验签扫描通过，8普通+7target策略负向拒绝通过。310发现/296通过/14条件跳过、CLI34；成品取消/可视标识、Source重建与源码级回滚fixture均通过。四包载荷与rc.1相同，旧98份冻结摘要不变。

相机入口只在操作者明确确认后开放计划页，不自动应用；裸Node/裸内部bridge与删配置降级都拒绝。初次确认120秒内启动，会话凭据绑定进程链/ID/策略，后台桥限2小时。仅本地准备，未连接/操作设备，真机PhaseA仍待另行授权。[回执](../action_reverse/action5/notes/evidence/2026-11-22_sdk_target_test/RESULT.md)。后补状态不改已签Source快照。
