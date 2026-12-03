# Action 5 Workbench · 开源许可清单（CP6，2026-12-02）

状态：**发布收口草稿，未公开发布；不构成法律意见。**
范围：`action5_enhance` 仓库、CP6 双平台产物（macOS DMG、Android APK）及其随包/内置组件。
核对时间：2026-12-02（以仓库 HEAD `439d78d` 之后的本地工作树与 `dist/` 实际产物为准）。
关联文件：[NOTICE.md](../NOTICE.md) · [THIRD_PARTY.md](../THIRD_PARTY.md) · [RIGHTS_REVIEW.md](../RIGHTS_REVIEW.md) · [REUSE.toml](../REUSE.toml) · [LICENSE](../LICENSE) · [LICENSES/](../LICENSES/) · [RELEASE_ALLOWLIST.csv](../RELEASE_ALLOWLIST.csv) · [RELEASE_NOTES_2026-12-02](RELEASE_NOTES_2026-12-02.md) · [verify-release.mjs](../workbench/verify-release.mjs)

---

## 0. 结论摘要

1. **仓库已有正式许可**：自有代码 `GPL-3.0-or-later`，自有文档/图 `CC BY-SA 4.0`。因此**不需要**新选
   Apache-2.0/MIT；建议保持现状（原因见 §1）。是否改成宽松许可属于用户决策，且需要全部贡献者同意。
2. **第三方组件**：DMG 内置 Node 22 / Python 3.12 / adb / libusb / PyUSB；APK 运行时只有 Kotlin
   stdlib（Apache-2.0，**当前未随包附许可文本**）。其余为构建/测试工具，不随包。
3. **材料分发决定**：`RedMagicCommon_8Gen2_devprg`（Qualcomm 签名 Firehose loader）
   按用户明确决定**随 APK/本地包打包**；其再分发许可风险由发布方承担，NOTICE 已声明。
   `self-built-abl-2026-11-30.img` 等预生成候选 ABL **不再打包**：公开构建在 EDL 备份后
   从本机 stock ABL 现场派生。DJI 固件/原厂 ABL/分区镜像、devinfo/userdata 转储仍不得进入
   公开源码或发布包。
4. **公开 APK 当前状态**：`Action5Workbench-2026-12-01-public.apk` 保留 loader、移除候选 ABL，
   自研路线从机内 stock 派生；`verify-release.mjs` 将 loader 记为 warn（许可风险），候选 ABL
   仍会 fail。公开前仍需补随包许可文本、发布签名与组合许可复核。
5. **随包许可文本仍有缺口**：DMG 缺 Android Platform-Tools NOTICE 与项目自身
   GPL/CC 声明/第三方总清单；APK 缺 Kotlin stdlib 许可文本；DMG 内置的能力包二进制
   **未附对应源码**（GPL 义务）。见 §6 P0 清单。
6. API 合约与文档按 `workbench/contract.json` + `release/WORKBENCH_CONTRACT_V1_*.md` 开源，
   与代码同仓库发布；不含密钥/序列号。

---

## 1. 自有代码许可（现状与建议）

### 1.1 现状

| 范围 | 当前许可 | 依据 |
| --- | --- | --- |
| `foundation/**`、`capabilities/**`、`tools/**`、`tests/**`、`workbench/**`、`examples/**` | `GPL-3.0-or-later` | `REUSE.toml`、`NOTICE.md`、根 `LICENSE`（GPLv3 全文）、`LICENSES/GPL-3.0-or-later.txt` |
| `**/*.md`、`knowledge/**`、`release/**`、`RELEASE_ALLOWLIST.csv` | `CC-BY-SA-4.0` | `REUSE.toml`、`NOTICE.md`、`LICENSES/CC-BY-SA-4.0.txt` |
| `third_party/ZIG-LICENSE.txt` | MIT | `REUSE.toml` |
| `third_party/MUSL-COPYRIGHT.txt` | musl 上游宽松许可（按上游 COPYRIGHT 逐作者） | `REUSE.toml` |
| 版权主体 | Action 5 Enhance contributors | `REUSE.toml` |

### 1.2 建议：保持 `GPL-3.0-or-later` + `CC BY-SA 4.0`

- 项目从 2026-11-19 起的候选/文档已经按这套许可对外声明（`NOTICE.md`、`REUSE.toml`、
  `THIRD_PARTY.md`、`RIGHTS_REVIEW.md`），历史候选也带同样声明；改成 Apache-2.0/MIT 属于
  **重新许可**，需要所有可识别贡献者同意，且已分发副本的许可不可撤回。
- GPL-3.0-or-later 与本项目“本地维护工具 + 必须能取回源码”的定位一致；APK/DMG 都是本地运行
  工具，没有服务端分发场景，copyleft 义务可通过随包/随发布提供源码满足。
- 若用户明确希望采用**宽松许可**（例如允许闭源再分发或 App Store 分发），建议选
  **Apache-2.0**（含专利授权）而不是 MIT；但这需要用户决策并重做全仓 SPDX 标注，不在 CP6 内自动执行。

> **待用户确认 U1**：是否保持 `GPL-3.0-or-later + CC BY-SA 4.0`？（默认建议：保持。）

### 1.3 组合许可待复核项（沿用 `RIGHTS_REVIEW.md`）

| 项 | 事实 | 状态 |
| --- | --- | --- |
| 相机侧 native 适配 | 自有预加载模块连接目标私有 ABI/框架；GPL 的系统库例外与组合范围 | **未完成**，沿用“本地许可清点完成、公开组合许可待复核” |
| 目标系统库 | 只借用相机系统已有组件，不复制 | 无再分发主张 |
| 静态 musl/Zig runtime | 相机侧 `a5CLI` 包内静态 ELF | 许可文本在 `third_party/`，但**未打进能力包归档**（见 §4/P0） |

---

## 2. 第三方依赖清单（按产物）

### 2.1 macOS DMG（`Action5-Workbench-2026-12-01-macOS.dmg`，内置运行时）

| 组件 | 版本/来源 | 用途 | 许可 | 随包许可文本 | 发布动作 |
| --- | --- | --- | --- | --- | --- |
| Node.js | v22.22.0（官方 darwin-arm64） | 内置本地服务运行时 | MIT（+ 捆绑依赖声明，`node/LICENSE` 含完整清单） | ✅ `runtime/node/LICENSE` | 保持；升级时同步文本 |
| Python | 3.12.16（python-build-standalone 20261124） | 设备准备/能力包后端 | PSF-2.0 | ✅ `runtime/python/lib/python3.12/LICENSE.txt` | 保持 |
| adb / fastboot | Android SDK Platform-Tools 37.0.1 | 设备连接 | Apache-2.0 + NOTICE | ❌ **缺 NOTICE**（`runtime/platform-tools/` 只有二进制） | **P0**：补 `third_party/portable/ANDROID-PLATFORM-TOOLS-NOTICE.txt` |
| libusb | 1.0.30 | PyUSB 后端 | LGPL-2.1-or-later | ✅ `runtime/licenses/libusb-COPYING.txt` | 保持；LGPL 动态库，需提供源码获取/可替换说明 |
| PyUSB | 1.3.1 | 用户态 USB | BSD-3-Clause | ✅ 在 `site-packages/pyusb-1.3.1.dist-info/LICENSE`（随包） | 建议汇总到 `runtime/licenses/` |
| edlclient（bkerler/edl） 3.62 | DMG Python runtime 内置 | EDL 写入 | GPL-3.0-or-later | `runtime/licenses/edlclient-GPL-3.0.txt`；源码 tar `third_party/python/edlclient-3.62-colorama-0.4.6.tar.gz` | 已随 DMG 分发；源码随仓库/发布源码包提供 |
| colorama 0.4.6 | DMG Python runtime 内置 | edlclient 终端输出 | BSD-3-Clause | `runtime/licenses/colorama-BSD-3-Clause.txt`；源码在同一 tar | 已随 DMG 分发 |
| AppKit / WebKit 等系统框架 | Apple SDK | App 壳 | Apple SDK 许可 | 不随包（系统提供） | 保持 |
| 内置能力包（0.4 四包） | 项目自有源码构建（`local-review` 通道） | 安装/回退演示 | GPL-3.0-or-later | 包内**无许可文本**；DMG 内**无对应源码** | **P0**：随包/随发布提供源码与许可，见 §4 |
| 项目签名公钥 | `release-public.pem`、`review-public.pem` | 导包验签 | 项目自生成（无版权问题） | 随包 | 注意两者 SPKI **当前相同**，见 U4 |

### 2.2 Android APK（`dev.action5.workbench`）

| 组件 | 版本 | 用途 | 许可 | 随包许可文本 | 发布动作 |
| --- | --- | --- | --- | --- | --- |
| Kotlin stdlib | 2.2.x（随 Kotlin 2.2.21 工具链） | 运行时库（打进 dex） | Apache-2.0 | ❌ **缺 LICENSE/NOTICE** | **P0**：APK assets 或发布包含 `LICENSE`/`NOTICE` |
| Android 平台类 | android-36 / minSdk 26 | 系统 API | Android SDK 许可 | 不随包（系统提供） | 保持 |
| JUnit | 4.13.2 | JVM 单元测试 | EPL-1.0 | 不打包（`testImplementation`） | 无需随包 |
| Gson | 2.11.0 | JVM 测试解析合约/HTTP | Apache-2.0 | 不打包（`testImplementation`） | 无需随包 |
| 构建工具 | AGP 8.13.2 / Gradle 8.13 / Kotlin 2.2.21 / JDK 21 / build-tools 35.0.0 | 构建期 | Apache-2.0 等 | 不打包 | 保持 |
| EDL 本地材料 | Firehose loader | CP3/CP4 PoC | Qualcomm 签名材料；按用户决定本地打包，再分发许可风险由发布方承担 | `assets/edl/NOTICE-cp4.txt` 已声明；公开 APK 保留 loader | 候选 ABL 已改为机内派生，不再打包；发布页注明许可风险 |

### 2.3 相机侧能力包（DMG 内置归档；不在 APK 内）

| 组件 | 用途 | 许可 | 状态/动作 |
| --- | --- | --- | --- |
| `a5-foundation-0.4.2`、`a5CLI-0.4.0`、`a5-photo-enhance-0.4.1`、`a5-devtools-ui-0.4.0` | 相机端扩展包（项目自有代码） | GPL-3.0-or-later | 二进制随 DMG；**源码在 `capabilities/**` + `tools/**`，但未随 DMG**；归档内无许可文本 → P0 |
| 静态 musl runtime（`c5_screen_capture`） | a5CLI 静态 C 运行时 | MIT 为主（musl 上游 COPYRIGHT） | 文本在 `third_party/MUSL-COPYRIGHT.txt`，未打进归档 |
| Zig runtime builtins | 编译进自有 ELF | MIT | `third_party/ZIG-LICENSE.txt`，未打进归档 |
| 可选包 `.sig` + 公钥 | 本地验收签名 | 项目自生成 | 随 DMG；签名身份说明见 §4 |

### 2.4 构建/测试工具（不随发布包）

Zig 0.16.0（MIT，构建机）、Playwright + Chrome（开发/验收，外部安装）、Swift CLT（构建）、
Python/Node 宿主解释器（开发机）、`edl_env` 内第三方 Python 包（仅研究环境）。
它们的许可由各自上游提供，不构成发布包分发；复现命令见 `REPRODUCE.md`。

---

## 3. 不可再分发 / 专有材料（硬边界）

> 以下材料**不随公开源码、不随公开 DMG/APK、不上传网络**。仓库 `git ls-files` 不含这些文件；
> `workbench/android/.gitignore` 明确忽略 `assets/edl/`。

| 材料 | 事实 | 归属/限制 | 当前本地状态 |
| --- | --- | --- | --- |
| `RedMagicCommon_8Gen2_devprg` | 1,768,340 B / `b85fb0e651f88f12e3c9b7b56c0f7229449c410f87fc20c6bc35698516383297` | Qualcomm/厂商签名的 Firehose programmer（RedMagic 8 Gen2 / SM8550），**无再分发权** | 用户自备于 `~/Library/Application Support/Action5 Workbench/Images/`；**CP4/CP5 APK 内嵌**（见 P0） |
| `self-built-abl-2026-11-30.img` | 1,048,576 B / `b5c0cebac4b685184f04387e462776d74bdabcc37e5d4793cf1f3ff1f1280734` | 2026-11-30 本地自建工程 ABL（基于厂商 ABL 的工程改造，非官方 ABL），**实验材料，不可再分发** | 同一 Images 目录；**CP4/CP5 APK 内嵌**（见 P0） |
| DJI 固件 / 原厂 ABL / 分区镜像 / userdata | 仓库只保留哈希、回执与清单引用 | DJI 专有；userdata 含他人隐私数据 | 未跟踪、未随包；`workbench/macos/build.sh` 与 DMG 内容检查会拒绝 `*.img/*.bin/abl*/devinfo*/userdata*` |
| DJI / QTI / Embedded Wizard 私有运行组件 | 不复制原厂可执行文件/共享库/完整反编译 | 专有 | 不随包；仅保留 ABI 声明与指纹 |

**公开构建要求**：

- Android：`workbench/android/build.sh` 目前把上述两文件复制进 `assets/edl/`（缺失只告警）。
  公开构建必须 **A. 删除该内嵌逻辑**，或 **B. 改为用户选择文件 + 运行时 SHA/大小校验**；
  当前本地 APK 只能内部验证，**禁止公开发布**。CP5B/CP6 收口时必须二选一。
- macOS：构建脚本已保证 DMG 内无上述材料（本次校验扫描 3,542 个文件，0 命中）。
- 任何 release note/下载页不得提供这些文件或其镜像链接。

---

## 4. 内置能力包（Foundation/photo-enhance）签名与分发限制

1. 四个 0.4 包（`dist/workbench-acceptance/`，DMG 内置）是**项目自有代码**，`GPL-3.0-or-later`；
   `build.json` 记录了四包 SHA-256（本次核对未变：foundation `eee914ec…`、a5CLI `e6c7f066…`、
   photo-enhance `c65ff4f0…`、devtools-ui `b3968670…`）。
2. 可选包（photo-enhance / devtools-ui）带 `.sig` 与 `release-public.pem`、`review-public.pem`：
   - 签名是**项目本地验收 Ed25519 密钥**，不是正式发行身份；当前 `release-public.pem` 与
     `review-public.pem` 的 SPKI **完全相同**（同一把钥匙），不满足“发布/复核独立密钥”的期望。
   - **待用户确认 U4**：是否为公开发布生成独立正式签名身份（release/review 分开），以及私钥保管/轮换方式。
3. **GPL 分发义务**：DMG 内置了四包二进制，但 DMG 未附 `capabilities/**` 源码与构建材料；
   公开发布必须同时提供对应源码归档（或随 DMG 附源码），并在发布页给出获取地址。当前仓库
   已含源码与 `REPRODUCE.md`，但**没有随 DMG 打包** → P0 待办。
4. 归档内没有许可文本（`LICENSE`/`COPYING`/`NOTICE` 均未命中）；公开前必须在包内或
   随包 `LICENSES/` 附 `GPL-3.0-or-later` 全文、musl COPYRIGHT、Zig LICENSE。
5. 包内不含 DJI 固件、厂商共享库或任何人的 userdata；native 适配只声明目标 ABI，不据此主张
   厂商组件的再分发权。组合许可（GPL + 私有 ABI）仍按 `RIGHTS_REVIEW.md` 待复核。

---

## 5. API 合约与文档开源

- `workbench/contract.json`（contract v1：15 个 capability / 23 条路由）、`workbench/contract.mjs`、
  `workbench/local-server.mjs` 等代码按 `GPL-3.0-or-later` 随源码发布。
- 合约说明文档 `release/WORKBENCH_CONTRACT_V1_2026-12-01.md`、跨平台计划/CP1–CP5 文档按
  `CC BY-SA 4.0` 随源码发布；不包含密钥、序列号、私有路径或厂商材料。
- 双平台必须使用同一 `contract_version = 1` 与同一 `web_dist_sha256`（CP6 硬门禁，见
  `workbench/verify-release.mjs`）。
- API 文档本身不单独授权第三方商标；README/发布页需保留“非官方、与 DJI 无隶属关系”声明。

---

## 6. 核对发现（按优先级）

### P0（公开分发前必须处理）

| # | 问题 | 证据 | 建议动作 |
| --- | --- | --- | --- |
| P0-1 | Qualcomm loader 随 APK 分发的许可风险（用户已决定本地打包） | 公开 APK 仍含 `assets/edl/RedMagicCommon_8Gen2_devprg`；`verify-release.mjs` 记为 `apk.bundled_loader` warn | 保留 loader 但 NOTICE/发布页明确 Qualcomm 材料与风险；候选 ABL 已移除并改为机内派生；如法务要求再改用户导入 |
| P0-2 | DMG/APK 缺项目自身许可文本与 `NOTICE`/`THIRD_PARTY` | DMG 内未找到根 `LICENSE`/`NOTICE`；APK 无 META-INF 许可 | v2/v3 脚本把 `LICENSE`、`LICENSES/`、`NOTICE.md`、`THIRD_PARTY.md`、本清单打进 DMG/App 资源、APK `assets/licenses/` |
| P0-3 | DMG 缺 adb Platform-Tools NOTICE；APK 缺 Kotlin stdlib 许可 | 运行时目录仅 adb/fastboot 二进制；APK 无 Kotlin 许可文本 | 补 `third_party/portable/ANDROID-PLATFORM-TOOLS-NOTICE.txt`；APK 附 Kotlin `LICENSE`（Apache-2.0） |
| P0-4 | DMG 内置四包二进制但未附源码/包内许可文本 | DMG 仅含 `dist/workbench-acceptance/*.tar.gz`；归档内无 LICENSE | 公开发布同时提供源码归档（仓库 + `REPRODUCE.md`），包内/随包补许可全文 |
| P0-5 | 未完成“公开组合许可”复核（GPL + 私有 ABI） | `RIGHTS_REVIEW.md` 自述 | 沿用“本地许可清点完成、公开组合许可待复核”；用户/法律复核后再公开发布 |

### P1（公开发布质量项，不阻断本地验证）

| # | 问题 | 建议 |
| --- | --- | --- |
| P1-1 | Android Debug 签名、macOS ad-hoc 且未公证 | 见 U2/U3；公开包应使用正式 release keystore + Developer ID/公证，或明确标注“技术预览、右键打开” |
| P1-2 | `release-public.pem` 与 `review-public.pem` 相同 | 分开发布/复核密钥；公钥可随包，私钥离线保管 |
| P1-3 | Node 运行时未裁剪（App 295 MB，含 npm/corepack） | 发布前裁剪到 `node/bin/node` + LICENSE，减小体积与许可清单面 |
| P1-4 | 第三方许可文本未集中 | 建议 `runtime/licenses/`（DMG）与 `assets/licenses/`（APK）各自齐全，并由 `verify-release.mjs` 检查必需文本存在 |

---

## 7. 待用户确认事项

| # | 事项 | 选项 | 默认建议 |
| --- | --- | --- | --- |
| U1 | 自有代码许可 | 保持 GPL-3.0-or-later + CC BY-SA 4.0 / 改 Apache-2.0 / 改 MIT | **保持**（无需重新许可） |
| U2 | Android 发布签名 | 继续 debug（仅内部）/ 新建 release keystore（正式公开） | 公开前新建 release keystore，用户离线保管 |
| U3 | macOS 发布签名 | 继续 ad-hoc（技术预览）/ Apple Developer ID + notarization | 公开前至少完成 Developer ID + 公证；否则下载页必须写清“右键打开” |
| U4 | 内置能力包与签名 | 随 DMG 内置（需同时给源码）/ 改为单独下载 / 保持本地 review 通道 | 随 DMG 内置 + 同页提供源码归档；release/review 密钥分开 |
| U5 | APK 的 loader/ABL 处理 | loader 本地打包 + ABL 机内派生 / 完全移除 | **loader 本地打包 + ABL 机内派生**（用户已决定；loader 许可风险由发布方承担） |
| U6 | 公开范围 | 仅源码（不含 DMG/APK）/ 源码 + DMG/APK 技术预览 / 完整公开 | 先源码 + 明确标注的技术预览，签名/许可齐备后再正式发布 |

---

## 8. 维护与校验

```sh
# 双平台产物结构/哈希/签名/材料边界/合约一致性（只读）
node workbench/verify-release.mjs --report dist/release-notes/2026-12-02/verify-report.json
# APK 重建后：重新生成发布清单并复核
node workbench/verify-release.mjs --emit-manifest dist/release-notes/2026-12-02/release-manifest.json
node workbench/verify-release.mjs --check-manifest dist/release-notes/2026-12-02/release-manifest.json
```

- 脚本会对“APK 夹带候选 ABL/镜像”“双平台 web hash 不一致”“DMG 合约漂移”“签名缺失”等直接 fail；loader 记为可审计 warn；
  对“Android Debug 签名”“macOS ad-hoc 未公证”等已知限制给 warn，`--strict` 时也视为失败。
- 本清单的 P0 项修完后，公开构建应达到 `fail=0`；warn 剩余项应在发布说明中逐条标注。
