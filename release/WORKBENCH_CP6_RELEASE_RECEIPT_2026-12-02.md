# CP6 发布收口回执（交付 lead，2026-12-02）

- 任务：`task-11`（CP6 双平台发布与开源收口），owner `cp6-release`
- 仓库：`/Users/raven/dev/action5_enhance`，基线 HEAD `439d78d`（CP5A 真机提交；本回执时 CP5B 仍在进行）
- 时间：2026-12-02 02:4x–03:0x CST；**未联网发布、未连接/操作相机、未安装 APK**
- 写作用域：`release/**`、`workbench/release/**`（未使用）、`dist/release-notes/**`、
  新增 `workbench/verify-release.mjs`。**未改** `workbench/android/**`、`workbench/web/**`、
  `contract.json`、`local-server.mjs`、`dist/web-dist/**`、`workbench/macos/build.sh`、
  `workbench/android/build.sh`、`AGENTS/CHANGELOG`。

## 1. 交付文件

| 路径 | 状态 | 说明 |
| --- | --- | --- |
| `workbench/verify-release.mjs` | 新增 | 双平台只读校验脚本（约 1,080 行；Node stdlib，无依赖） |
| `release/RELEASE_NOTES_2026-12-02.md` | 新增 | 发布说明（范围/完成度/产物 hash/已知限制/安装校验/blockers/临时 hash 说明） |
| `release/OPEN_SOURCE_LICENSE_INVENTORY_2026-12-02.md` | 新增 | 开源许可清单（自有/第三方/DMG+APK 随包文本/不可分发材料/P0/P1/待用户确认） |
| `release/WORKBENCH_CP6_RELEASE_RECEIPT_2026-12-02.md` | 新增 | 本回执 |
| `README.md` | 修改（仅文档） | 顶部新增「双平台发布（CP6 收口）」下载/校验/平台支持段 |
| `workbench/README.md` | 修改（仅文档） | 新增「双平台发布与校验」段 |
| `workbench/QUICKSTART.md` | 修改（仅文档） | 顶部新增 CP6 发布/校验指针 |
| `dist/release-notes/2026-12-02/README.md` | 新增 | 校验材料目录说明 + 临时 hash 说明 + 重跑命令 |
| `dist/release-notes/2026-12-02/RELEASE_NOTES_2026-12-02.md` | 新增（副本） | 发布说明副本 |
| `dist/release-notes/2026-12-02/OPEN_SOURCE_LICENSE_INVENTORY_2026-12-02.md` | 新增（副本） | 许可清单副本 |
| `dist/release-notes/2026-12-02/SHA256SUMS.txt` | 新增 | 两平台产物 + `dist/web-dist/manifest.json` SHA-256（`shasum -c` 已验证 OK） |
| `dist/release-notes/2026-12-02/release-manifest.json` | 新增（脚本生成） | 结构化发布清单（**临时快照**） |
| `dist/release-notes/2026-12-02/verify-report.json` | 新增（脚本生成） | 逐项校验报告（当前 exit=1，见 §3） |
| `dist/release-notes/2026-12-02/verify-release.mjs` | 新增（副本） | 校验脚本副本（权威版本在 `workbench/`） |

`dist/` 在 `.gitignore` 内（`/dist/`），所以 `dist/release-notes/**` 只在磁盘交付、不入 git；
`release/**` 与脚本为待提交文件（未提交，避免与 CP5B 活动工作树冲突）。

## 2. 双平台产物与 hash（2026-12-02 02:39 CST 快照）

| 产物 | 字节 | SHA-256 | 内置 web_dist_sha256 | contract | 签名 |
| --- | --- | --- | --- | --- | --- |
| `dist/macos/Action5-Workbench-2026-12-01-macOS.dmg` | 105,853,459 | `80693acee4a3e37940918b98c8e78a804692dc749ba3c19a8e03292e74763df1` | `1cdbb47415a2f99d40d93bfcc7207988477a8a69d101f3b5e0b25996b50cc836`（旧） | 20 路由 / 13 capability（旧） | ad-hoc；无 TeamIdentifier；未公证；codesign verify 通过、spctl rejected（预期） |
| `dist/android/Action5Workbench-2026-12-01-cp5.apk` | 2,233,480 | `8b355402af6636391277f71042423f8b118e727ab7e6c38b3cd929f4a0a2c785` | `8f629c78ab8c24d6cc1ceba596451194328146c597d33cb9dc3d2d6543270b5b`（=当前源） | 23 路由 / 15 capability（dex 路由全覆盖、源码表一致） | Android Debug（CN=`Android Debug`；v2；证书 SHA-256 `c6136fea…`） |
| `dist/android/Action5Workbench-2026-12-01-cp4.apk`（历史） | 2,019,033 | `0f2a8ae3f14306530d8d34cb8b4073ca4d9f63a2b89aae33eb326464ca6c65d6` | `46bd4b0741d7dc5c6b405cbbd402c6b5aef0ce614e9ccb915f7d2b4668beade8` | 22 路由 / 13 capability（CP4 时点） | Android Debug |

共享前端 `dist/web-dist`：contract_version `1`，`web_dist_sha256=8f629c78…`；
`app.js 6690faef…(65,644 B)`、`index.html c32802a9…(18,780 B)`、`style.css 9a8a1778…(41,131 B)`。

### 临时 hash（最终产物出来后必须重跑更新）

1. **CP5 APK 的 SHA-256/字节是临时的**：CP5B 完成后会重建 APK（前端 hash 预计不变
   `8f629c78…`，代码/support assets 会变 → APK SHA 变）。
2. **DMG 的 SHA-256 是临时的**：当前 DMG 是 2026-12-01 20:33 用旧前端构建，内置
   `1cdbb474…`；CP6 要求双平台同 hash，**必须用当前 `dist/web-dist` 重建 DMG** 后 hash 才有效。
3. CP4 APK 只作历史/回归对照，不作为发布产物。
4. 因此 `release-manifest.json`、`verify-report.json`、`SHA256SUMS.txt` 均为临时快照。
5. 另注：`release/WORKBENCH_ANDROID_CP5_2026-12-01.md` §10 记录的 APK
   （2,050,221 B / `9a6cc75…` / web `46bd4b07…`）是 CP5A 首次构建；`dist/android` 当前
   CP5 APK 已在 02:39 用新前端重建为 2,233,480 B / `8b35540…` / web `8f629c78…`；
   文档与磁盘产物不一致，以磁盘产物 + 本回执为准（未改该文档，避免与 CP5 子代理冲突）。

## 3. 校验结果（`workbench/verify-release.mjs`）

命令：`node workbench/verify-release.mjs --report dist/release-notes/2026-12-02/verify-report.json`
结果：**exit=1**；`pass=19 warn=7 fail=4 info=2`（`release_ready=false`，符合预期）。

### FAIL（公开发布 blocker）

| id | 内容 |
| --- | --- |
| `apk.public_materials` | CP5 APK 夹带不可分发材料：`assets/edl/RedMagicCommon_8Gen2_devprg`（Qualcomm loader）、`assets/edl/self-built-abl-2026-11-30.img`（候选 ABL） |
| `dmg.contract` | DMG 内置 contract.json 与仓库漂移：缺 `/api/adb/verify`、`/api/edl/read`、`/api/edl/write`；macos/linux/android 能力表缺 `edlRead/edlWrite`；android `adb:false≠true` |
| `cross.web_dist` | APK `8f629c78…` ≠ DMG `1cdbb474…`（同一前端要求同 hash） |
| `macos-dmg.expected_web_dist` | DMG 内置 hash ≠ 当前 `dist/web-dist`（需重建） |

### WARN（已知限制，发布说明已记录）

- APK Android Debug 签名（非发布签名）；DMG ad-hoc 未公证、TeamIdentifier 空、spctl rejected（预期）；
- CP4 历史 APK 缺 CP5A 新增路由/旧 web hash（历史产物，仅留档）；
- 其余 pass：产物 SHA-256、APK/DMG web 逐文件+聚合 hash 自校验、APK badging/包名/版本、
  APK dex 23 条合约路由全覆盖、Android 源码合约表与仓库一致（15 能力/23 路由）、
  DMG `hdiutil verify`/`codesign --verify --deep --strict`、DMG 无 loader/ABL/镜像（扫描 3,542 文件）、
  双平台 contract_version/版本号一致、DMG 内置运行时版本（Node 22.22.0/Python 3.12.16/adb 37.0.1/PyUSB 1.3.1/edlclient missing）。

### 脚本自测

- `--help`、默认运行、`--skip-dmg`、`--strict`、`--report`、`--emit-manifest` 均验证；
- `--check-manifest` 正例通过、篡改 SHA-256 的清单能正确报 fail；
- `shasum -a 256 -c SHA256SUMS.txt` 四项全部 OK；
- 从 `/tmp` 以绝对路径调用同样可用（REPO_ROOT 由脚本位置推断）；
- `--no-poc-material-fail` 可把材料项降为 warn（仅供结构排查，默认 fail）。

## 4. 开源许可要点（详见清单）

- 已有 `LICENSE=GPL-3.0`（`NOTICE`/`REUSE` 声明 `GPL-3.0-or-later`），文档 `CC BY-SA 4.0`；
  **建议保持**，不建议改为 Apache/MIT（重新许可需贡献者同意）。
- 不可再分发：Qualcomm loader、本地候选 ABL、DJI 固件/原厂 ABL/分区镜像/userdata；
  仓库 `git ls-files` 无这些文件；DMG 已扫描无命中；**当前本地 APK 内嵌 loader+ABL，禁止公开分发**。
- 随包许可文本缺口（P0）：adb Platform-Tools NOTICE、Kotlin stdlib LICENSE（APK）、
  项目自身 GPL/CC 文本与 NOTICE/THIRD_PARTY 未打进 DMG、内置 0.4 能力包无许可文本且 DMG
  未附其源码（GPL 分发义务）。
- 内置包签名：local-review Ed25519，`release-public.pem` 与 `review-public.pem` SPKI 当前相同；
  建议公开前分开发布/复核密钥并确认正式身份（用户 U4）。

## 5. 待用户确认（license/签名）

- **U1** 自有代码许可：保持 `GPL-3.0-or-later + CC BY-SA 4.0`（建议）/ 改 `Apache-2.0` / `MIT`。
- **U2** Android 发布签名：继续 debug（仅内部）/ 新建 release keystore 并离线保管。
- **U3** macOS 签名：继续 ad-hoc 技术预览 / 申请 Apple Developer ID + notarization。
- **U4** 内置能力包与签名：随 DMG 内置（需同页给源码）/ 单独下载 / 保持 local-review；
  release 与 review 密钥是否分开。
- **U5** APK 的 loader/ABL：完全移除（建议）/ 用户自备导入（需文件选择+SHA 校验）。
- **U6** 公开范围：仅源码 / 源码+技术预览产物 / 完整公开。

## 6. 未完成项 / 交接

| # | 项 | 归属/判据 |
| --- | --- | --- |
| B1 | macOS DMG 用当前 `dist/web-dist` 重建 | `workbench/macos/build.sh` 重跑后，`verify-release.mjs` 的 `cross.web_dist`/`macos-dmg.expected_web_dist`/`dmg.contract` 转 pass |
| B2 | APK 移除 loader/候选 ABL（或改用户导入） | `apk.public_materials` pass；需改 `workbench/android/build.sh`（CP5B/后续） |
| B3 | CP5B 包生命周期与最终 APK | CP5B 完成并重建 → 重跑脚本 + `--emit-manifest`，更新本回执 §2/§3 的临时 hash |
| B4 | 正式签名决策与随包许可文本补齐 | 见清单 §6 P0-2/3/4；决策后再做公开包 |
| B5 | 最终发布页/EXTERNAL 发布 | 本轮**未做**（未联网）；lead 决定后另行执行 |

**CP5B 完成后的标准动作**（lead 或 CP6 复核人可复制）：

```sh
cd /Users/raven/dev/action5_enhance
node workbench/verify-release.mjs \
  --report dist/release-notes/2026-12-02/verify-report.json \
  --emit-manifest dist/release-notes/2026-12-02/release-manifest.json
shasum -a 256 dist/macos/*.dmg dist/android/*.apk dist/web-dist/manifest.json \
  > dist/release-notes/2026-12-02/SHA256SUMS.txt
node workbench/verify-release.mjs --check-manifest dist/release-notes/2026-12-02/release-manifest.json
```

## 7. 边界确认

- 没有连接/唤醒/操作相机，没有 `adb install`，没有 EDL，没有写任何设备或网络发布。
- 只读 DMG 挂载/卸载、`unzip -p`、`apksigner/codesign/aapt/hdiutil` 校验均为本地只读操作。
- 未修改 CP5B 占用的 `workbench/android/**`；`workbench/web/**`、`contract.json`、
  `local-server.mjs`、`dist/web-dist/**`、既有构建脚本均未改。
- `dist/release-notes/**` 未包含 loader/ABL/固件/userdata（已扫描确认）。

---

## 最终快照补充（03:35）

- 已将 DMG 用当前前端重建为 `Action5-Workbench-2026-12-01-macOS.dmg`，SHA-256 `c016d339…`；双平台同 web hash 门禁转 PASS。
- 已生成**公开 APK** `Action5Workbench-2026-12-01-public.apk`（从 CP5B 包移除 loader/ABL/NOTICE-cp4，重新 zipalign+debug 签名），SHA-256 `f7d33b8b…`；`verify-release.mjs` 25 pass / 5 warn / 0 fail。
- 已安装公开 APK 到 Xiaomi 14 验证：`/api/state` 正常、`/api/adb/verify` 200 root=true、三服务 active。
- CP5B 包生命周期真机通过，最终相机扩展包状态回空。
- 临时 hash 段落仅作历史；最终值以本快照和 `dist/release-notes/2026-12-02/release-manifest.json` 为准。
