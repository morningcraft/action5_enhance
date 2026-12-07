# AUDIT 0.5.1 — 独立代码审计报告

- 审计对象：`/Users/raven/dev/action5_enhance`（main，未提交 0.5.1 改动）
- 审计范围：`git diff v0.5.0`（84 行新增 / 15 行删除，diff SHA-256 `3dceff8f…`）+ 未跟踪文件
- 审计时间：2026-12-07 22:50–23:00 CST（工作树快照：上述 diff hash 在审计期间稳定）
- 审计方式：只读代码审查 + 构建产物/签名离线验证 + build.sh 1g 段落隔离模拟；**未改源码、未发布、未接设备**
- 审计员：audit-051（独立于实现方）

---

## 0. 结论摘要

**没有发现 0.5.1 代码改动本身的功能性阻断 bug**；`installSignature()` 的免签边界在静态分析下没有被绕过的路径（详见 §6.1）。`PackagePlanner`/依赖逻辑与 macOS `package_bridge.py` 的 plan 语义一致，未发现新增组合漏洞（§6.2）。244 项 JVM、20 pass/4 warn/0 fail verify、catalog/包签名矩阵均可复现（§10）。

**但有 1 个发布阻断级问题（B1）和 5 个 major 问题**，其中三项是本次审计新发现、且都可归因到 0.5.1 的改动或本版发布流程：

| 级别 | 数量 | 关键问题 |
|---|---|---|
| Blocker | 1 | B1：公开 APK 用本机 **debug keystore（默认口令可用）** 签名，而 0.5.1 让随包默认包（foundation/a5CLI）**免 Ed25519 验签直接安装** → 相机侧载荷的信任锚只剩这把弱密钥 |
| Major | 5 | M1：`build.sh` 1g 在**原厂 macOS（LibreSSL）上把合法签名判为无效并中止构建**，无 openssl 时又静默跳过；M2：1g 不覆盖默认包、PEM 检查是死代码，与 macOS `verifyDefaults` 不对等；M3：Android 构建**不重建 `dist/web-dist`**——已实际造成 0.5.0 APK 打包的是 0.4.1 前端（逐字节一致），`verify-release` 检测不到；M4：`apply()` 端到端**零测试**，新增测试只测纯 helper；M5：`build.sh`/BUILDING.md 的版本默认值仍 0.4.0，按文档构建会产出错名 APK 并覆盖已发布 0.4.0 产物 |
| Minor | 6 | m1：`stored` 签名优先会在**下次 profile 变更**后让随包 optional 安装必然失败（重演 0.4.1 报错现象）；m2：Android 不校验 build.json `protocol`/默认包齐全；m3–m6：发布/回滚/支持文档口径不一 |
| Nit | 5 | 死代码、误导性 OK 文案、测试名固化坏行为、安全常量放错模块、启动脚本 label 陈旧 |

**发布建议**：0.5.1 的功能修复可以出；但（a）公开分发前必须先解决 B1 的签名身份（或对默认包补签名），（b）M3/M5 的构建流程必须在下次构建前修掉，（c）M1 会让任何没有 OpenSSL 3 的 Mac 无法复现构建，发布记录里应写明依赖。

---

## 1. 审计快照与已核验产物

| 项 | 值 |
|---|---|
| `git diff v0.5.0` | SHA-256 `3dceff8ffe795e802856ff7d8a38cecabcc794578c40d4d01987129eef34a612`（84+/15-） |
| 0.5.1 APK | `f22fbc04966db67edf6e158f6979159e81b73a72f2d2426862dde141e9100d56`（2,453,504 B，versionCode 202612071 / versionName 0.5.1） |
| 0.5.1 DMG | `680c8edf840320e841881350ec581f650353f403aca693933c0b1e9bb521ccce`（106,911,416 B） |
| web-dist | `328983e628d201cee85c6d0fefe39ff4a6a4916209738f85d681d659d19bf9b7`（APK、DMG、`dist/web-dist`、现源重算四方一致，§4） |
| JVM | `app/build/test-results/testDebugUnitTest/TEST-*.xml` 汇总 **244 tests / 0 failures / 0 errors / 0 skipped**（21:49 构建） |
| verify-release | `dist/macos/verify-0.5.1.json`：pass=20 warn=4 fail=0 |
| 工作树 | 8 个已修改文件 + 6 个未跟踪文件（其中 release/*.md 5 个、PackageDefaultsInstallTest.kt 1 个） |

---

## 2. Blocker

### B1. 0.5.1 的“默认包免签安装”把相机载荷信任锚压到一把本机 debug keystore 上（公开分发阻断）

**位置 / 证据**
- 免签放行：`workbench/android/app/src/main/java/dev/action5/workbench/PackageService.kt:417-429`（`bundledDefault = stored == null && entry.bundled && id in PackagePlanner.DEFAULT_PACKAGES`，返回 `null` 表示跳过 `verifySignature`）；`apply()` 的调用点 `:328-342`。
- 相机侧不再有第二道签名闸：`foundation/host/packages.py:164-190`（`load_archive` 只校验成员路径/权限/manifest SHA，**无任何 Ed25519 校验**）；因此 app 端验签是唯一闸门。
- 安装包签名身份（同机实测）：

```
$ apksigner verify --print-certs Action5Workbench-0.5.1-2026-12-07-public.apk
Signer #1 certificate DN: C=US, O=Android, CN=Android Debug
Signer #1 certificate SHA-1 digest: 992ef2b7297f6c80b410c70517213c3bc16d75a9
$ apksigner verify --print-certs {0.4.0,0.4.1,0.5.0}.apk   # 0.4.0/0.4.1/0.5.0/0.5.1 全部同一 SHA-1
$ keytool -list -keystore ~/.android/debug.keystore -storepass android   # 口令就是默认 "android"，keytool 成功
SHA1: 99:2E:F2:B7:29:7F:6C:80:B4:10:C7:05:17:21:3C:3B:C1:6D:75:A9
```

- 0.5.1 之前：所有包（含 foundation/a5CLI）都要求 Ed25519 签名，签名私钥离线保存（capability key 在本机 `~/.config/…`，release key 私钥缺失）。0.5.1 之后：foundation/a5CLI **不再要求**任何 Ed25519 签名——只要 APK 签名者与已安装版本一致，Android 就会把它当作正常升级，用户点“安装扩展”后 app 会把 APK 里的 `assets/a5-packages/a5-foundation-*、a5CLI-*` 以 root 身份推进相机 `/usr/lib` + systemd 单元。
- 结论：更新链的信任锚 = 一把口令为 `android` 的本机 debug keystore。拿到该 keystore 文件（或构建机账号）的任何一方都能签发“官方升级包”，无需 release/capability 私钥。

**为什么算 blocker**：0.4.0/0.5.0 也发的是 debug 签名 APK，但那些版本没有“免签安装”路径，Ed25519 签名仍能拦住被改过的 foundation。0.5.1 把这个额外闸门去掉了，风险等级在**公开分发**语境下显著上升。
**若发布负责人已明确接受 debug 签名策略**（`verify-0.5.1.json` 的 `apk.signature` warn、RELEASE_NOTES 第 23 行），本项可降级为“已接受风险”，但必须在 0.5.1 release notes 里把“debug 签名可被同 keystore 冒充 + 默认包已免签”写清楚，而不是只写一句“公开分发需确认发布密钥策略”。

**修复建议（任一）**
1. 公开发布前换成受控 release keystore（注意：切 key 会导致必须卸载重装，app 私有 imports 丢失；相机侧包状态不受影响）——需与用户确认。
2. 更小的改动、且**本机现在就能做**：打包时用 capability 私钥给 foundation/a5CLI 各生成 `.sig`，APK 里同时带 `build.json.sig`，`PackageCatalog` 加载时按 macOS `verifyDefaults` 同样方式验（代码注释“the packaging host has no release private key”只对旧 release key 成立；capability 私钥就在本机，实测公钥匹配）：

```
$ ls -l ~/.config/action5-enhance/signing/release-ed25519-v1/release-private.pem   # 存在
$ openssl pkey -in ~/.config/action5-enhance/signing/release-ed25519-v1/release-private.pem -pubout | shasum -a 256
41de0b94ca5dce34732e1020f2972671a80b8b4651e947d4da37f73b5a42efd2  -
41de0b94ca5dce34732e1020f2972671a80b8b4651e947d4da37f73b5a42efd2  workbench/capability-release-public.pem
```

---

## 3. Major

### M1. `build.sh` 1g 在原厂 macOS（LibreSSL）上对**合法签名**硬失败，且报错误导；无 openssl 时静默跳过；空 glob 仍打印 OK

**位置**：`workbench/android/build.sh:335-359`（新块）。关键行：`:342` `command -v openssl`、`:343` 空 glob、`:348-349` `openssl pkeyutl … -rawin`、`:354` fail、`:356` OK、`:358` 跳过警告。

**证据**（把 1g 块原样抽出，在 /tmp 用真实 APK 资产跑隔离模拟）
- 原厂 macOS 只有 LibreSSL：`/usr/bin/openssl version` → `LibreSSL 3.3.6`，`pkeyutl` **不支持 `-rawin`/Ed25519**。用 `PATH=/usr/bin:/bin:/usr/sbin:/sbin` 跑 1g 块：

```
错误：随包可选能力包签名无效：a5-devtools-ui-0.4.0-…a5pkg        exit=1
```
同一批 `.a5pkg/.sig` 用 Homebrew OpenSSL 3.6.4 验是**通过**的（photo-enhance←capability、devtools-ui←release，见 §10）。即：换一台没有 Homebrew openssl 的 Mac，0.5.1 的 Android 构建会**必然失败**，且错误信息指向“签名无效”，会误导排障方向。
- 没有 openssl 时（`PATH` 指向空目录）→ 只打印 `警告：没有 openssl，跳过随包签名校验`，构建继续 `exit=0`：门禁可被环境静默绕过（这正是 0.4.1 那类“构建期没验、用户现场才炸”的模式）。
- optional 目录为空或不存在 → 循环体不执行，仍打印 `随包签名校验    : OK（release + capability 双公钥）`，`exit=0`（**0 个文件被验却报 OK**）。
- 负向行为正确：篡改一个 `.sig` → `exit=1`（fail-closed 生效）。

**建议**：把 `command -v openssl` 换成能力探测（`openssl pkeyutl -help 2>&1 | grep -q -- -rawin`）或改用项目已依赖的 `node`（`crypto.verify(null, …)` 支持 Ed25519）做验签；探测不到时**在存在随包 optional 的情况下 fail**（而不是跳过）；统计 `verified_count`，>0 才打印 OK，否则明确输出“未发现可选包/未执行校验”。

### M2. 1g 覆盖面与 macOS `verifyDefaults()` 不对等：默认包无签名校验，且两把 PEM 检查是死代码

**位置**
- Android 端：`build.sh:335-359` 只验 `$A5_PACKAGE_DIR/optional/*.a5pkg.sig`；**默认包（foundation/a5CLI）与 build.json 无任何签名校验**。APK 实测也不含任何默认包签名：

```
$ unzip -l …0.5.1…apk | grep a5-packages   # 只有 4 个 .a5pkg + build.json + optional 两个 .sig
has build.json.sig in APK assets: False
```
- macOS 端：`workbench/local-server.mjs:85-106` `verifyDefaults()` 要求 `build.json.sig` 用 release key 验过（`:87-91`），且每个被选默认包 `file + ".sig"` 也验（`:101-104`）；启动时 `:107` 执行一次、apply 前 `:379` 再执行一次；Mac App 还会传入 `--release-key`（`workbench/macos/Sources/WorkbenchServer.swift:206-212`）。而 `dist/workbench-acceptance/` 里 `build.json.sig` 与两个默认包 `.sig` 都在（实测均能用 `workbench/release-public.pem` 验过）。
- 所以：macOS 的默认包是“双重签名（build.json + 每包）”，Android 的默认包是“零签名、只靠 APK 签名 + build.json 自算 SHA”。`build.json` 的 SHA 是**构建时从同一目录现算的**（`build.sh:262-289`），它只能防打包后损坏，**不能证明 dist 里的默认包是原作者签名的那一份**；而这个目录正是本机可写、且历史上多次被重建的地方。这与 B1 叠加，构成“本机 dist 被替换 → 无告警 → 装进相机”的供应链缺口。
- 新块里 `:339-341` 的两把 PEM 存在性检查是**死代码**：`:207-210`（1e）已经 `[[ -f source ]] || fail` 后 `cp`，且构建后 `:497`（`A5_HOST_CHECK == 7`）已断言 APK 内包含两把 PEM。实测在只跑 1g 块的隔离环境删掉 capability PEM 才会触发。注释声称防 0.4.1 回归，但 0.4.1 的问题是**构建脚本当时根本没有这段 copy**（`capability-release-public.pem` copy 由 `8c5cbc3` 加入，晚于 0.4.1），不是“素材目录缺文件”。

**建议**：Android 打包时把 `build.json.sig` + 两个默认包 `.sig` 一并放进 assets，由 `PackageCatalog` 用 `release-public.pem` 验（与 macOS 行为对齐；若走 B1 建议 2 则用 capability key 签）；或在 1g 里显式校验 `$BUNDLES/build.json.sig` 和每个默认包的 `$BUNDLES/<name>.sig`（dist 里现成有）；PEM 检查要么删掉，要么改成“APK 内断言”以免误以为新增了保护。

### M3. Android 构建不重建 `dist/web-dist` + 版本默认值陈旧 → 0.5.0 APK 实际打包了 0.4.1 前端；`verify-release` 检测不到

**位置**
- `build.sh:82-98`：Android 优先用 `$ROOT_DIR/dist/web-dist`（`WEB_DIST=${A5_WEB_DIST:-$ROOT_DIR/dist/web-dist}`），**只拷贝不重建**；macOS `workbench/macos/build.sh:84-90` 则每次构建都 `node workbench/build-web-dist.mjs` 重新生成。
- `build.sh:28-29`：`WORKBENCH_VERSION="${A5_VERSION:-0.4.0}"`、`RELEASE_DATE="${A5_RELEASE_DATE:-2026-12-01}"`；`:401` 用它们拼产物名，而 `build.gradle.kts:21-22` 的 versionName/versionCode 是**独立硬编码**的。
- `workbench/verify-release.mjs:841-848`：期望值来自 `dist/web-dist`（`:842`），不是 `workbench/web` 现源；`:942-947` 只把产物和这个期望比对。没有任何步骤校验“dist/web-dist 是否比源旧”。

**证据（0.5.0 已知缺陷，0.5.1 才修好）**
- v0.4.1 与 v0.5.0 的 `workbench/web` 哈希、以及 0.5.0 APK 内资产哈希：

```
v0.4.1 app.js  eb384039…  (74187 B)   v0.5.0 app.js  4d57f056… (78134 B)
0.5.0 APK assets/web/app.js = eb384039… (74187 B)      # 与 v0.4.1 逐字节一致
0.5.0 APK assets/web/manifest.json → web_dist_sha256 c1a45c3f…, bytes 74187/19262/42199
```
- 0.5.0 DMG 内的 web-dist 则是 `6cf0b359…`（78134/19824/43112，v0.5.0 源）。**两个 0.5.0 产物带了不同前端**；APK 的在线能力包“最小面板”（0.5.0 的新增项）不可能出现在该 APK 里，而 0.5.0 的 CHANGELOG/release notes 声称 Android 已接入在线面板。
- 按当前 `verify-release` 的 `cross.web_dist`（`:922-924`），这对产物本应报 fail；说明 0.5.0 的“verify 20 pass”不是对最终这两个文件跑的（或没跑双平台比对）。0.5.1 的 `verify-0.5.1.json` 才真正包含 `cross.web_dist: pass`。
- 0.5.1 已修：`dist/web-dist` 于 21:49 重建为 `328983e6…`，从现源重算一致（§10），APK/DMG 双平台一致。
- 但流程缺口仍在：任何人下次只改 `workbench/web` 而不手动重建 `dist/web-dist`，会再次静默产出“前端与源码不一致但 verify 通过”的包。
- 另外 `:401` 的产物名不参与任何校验：按 `BUILDING.md` 直接跑 `./workbench/android/build.sh` 会生成 `Action5Workbench-0.4.0-2026-12-01-public.apk`（内含 versionName 0.5.1），并**覆盖已发布 0.4.0 的产物文件**（该文件现仍存在于 `dist/android/`，其 SHA 已写进 0.4.0 release notes）。

**建议**：Android 构建开头强制 `node workbench/build-web-dist.mjs "$ROOT_DIR/dist/web-dist"`（与 macOS 对齐，失败即 fail）；`verify-release` 增加“把 `workbench/web` 重建到临时目录并与 `dist/web-dist` 比对”的检查；build.sh 增加 aapt 校验 `versionName == $WORKBENCH_VERSION` 且产物名与之一致，否则 fail；版本/日期默认值改为必填或从 `build.gradle.kts` 派生。

### M4. `PackageService.apply()` 端到端零测试覆盖；新增测试只测纯 helper；类注释与实际不符

**位置 / 证据**
- 新测试 `workbench/android/app/src/test/java/dev/action5/workbench/PackageDefaultsInstallTest.kt:37-79`：5 个用例全部直接调用 `PackageService.installSignature(...)`（纯函数），没有任何 arch/verify 调用。
- 全仓测试 **没有任何地方构造 `PackageService`**：

```
$ grep -rn 'PackageService' workbench/android/app/src/test
… 仅 PackageDefaultsInstallTest 的 5 处 installSignature 调用（无 new PackageService、无 apply/plan 调用）
```
- 但 `PackageService.kt:21-29` 的类注释仍声称 “the whole import → plan → apply → engineering → recover flow is exercised in JVM tests with a scripted shell” —— 与实际不符（这条注释早于 0.5.0 就已不成立）。
- 后果：0.5.0 的 Bug A（默认包被强制验签）**本可以**被一个 `PackageService` + scripted `DeviceConnector` + `TestArchives` 的端到端测试挡住；现在的 5 个 helper 测试只验证了“分支选择”，没有验证“apply 真的跳过 verify 并调用 device.operation”“可选包仍验签”“失败文案”“plan token 与 import 变更的组合”。`verifySignature` 与 `installSignature` 的接线错误仍是测试盲区。
- 244 项总数属实（`TEST-*.xml` 汇总），其中新增只有 5 项；PackageImportTest 的 14 项里已有双公钥真实资产用例（`:187-227`，photo-enhance→capability、devtools-ui→release），这部分新逻辑**有**覆盖。

**建议**：新增一条 `PackageService` 端到端测试（注入假 `PackageCatalog`/`ImportsStore`/`ArchiveImporter`/`DeviceConnector`，用 `TestArchives` 生成签名包）：断言 foundation/a5CLI 无签名也能走到 `device.operation`、photo-enhance 无签名被拒、错签名被拒、篡改后 token 失配；并修正 `PackageService.kt:21-29` 的注释。

### M5. 版本/构建默认值与发布实际值脱节，按文档构建会产出错名产物并覆盖旧发布

**位置**
- `workbench/android/build.sh:28-29`：默认 `A5_VERSION=0.4.0` / `A5_RELEASE_DATE=2026-12-01`；`:401` 产物名取这两个值。
- `BUILDING.md`（Android 段）只写 `./workbench/android/build.sh`，**未提** `A5_VERSION`/`A5_RELEASE_DATE`；同文件 macOS 示例写的是 `A5_VERSION=2026-12-01 bash workbench/macos/build.sh`（把日期当版本号，错误示例）。
- `workbench/android/app/build.gradle.kts:21-22` 硬编码 0.5.1/202612071，与 `build.sh` 无任何一致性校验。
- 对比：0.5.1 的实际产物名是对的，说明构建时手工传了 `A5_VERSION=0.5.1 A5_RELEASE_DATE=2026-12-07`（MACOS_0.5.1_VALIDATION 记录的是 macOS 侧传参，Android 侧构建命令未留记录）。
- 实测 `dist/android/Action5Workbench-0.4.0-2026-12-01-public.apk` 仍在（0.4.0 发布件），被同名覆盖后无法从文件名辨认。

**建议**：版本号单一来源（建议 `A5_VERSION` 必填，写入 gradle `-PversionName` 或在构建后 aapt 断言）；构建后校验产物名/versionName/versionCode 三者一致；BUILDING.md 补 Android 0.5.1 构建命令与 openssl 3 依赖（M1）；旧发布产物移到 `dist/android/archive/` 或加只读保护。

---

## 4. Minor

### m1. `stored` 签名优先会在 profile 变更后让随包 optional 安装必然失败（重演 0.4.1 现象）

- `PackageService.kt:422`：`val signature = stored?.signature ?: entry.signature` —— **先**用 `imports.load()` 里的原始记录（`:323` `val imported = imports.load()`，`:327` `val stored = imported[id]`），而 **`available()` 是过滤过 profile 的**（`:81-83`：`stored.manifest.profile != profile.id → continue`）。
- 构造：app 升级后 `target-profile.json` 变更（下个固件版本就会发生）→ `files/imports/<optional>.json` 旧记录仍在，`available()` 跳过它、回落到随包 optional 条目；但 `apply()` 仍取旧记录的 `stored.signature` 去验**随包 archive** → 必然 `400 import_invalid「安装前验签失败。请重新导入能力包。」`，且错误信息误导（用户没有“重新导入”的可用包）。同理，若 app 私有目录被写入同 id 的伪造记录，会永久阻断该 optional 的随包安装（DoS，非绕过；签名仍验不过）。
- 当前 0.5.0→0.5.1 profile 未变，所以**本版不触发**，但属于“下次固件变更就会踩”的定时炸弹，且报错与 0.4.1 的 Bug B 几乎一样，会被误判为回归。
- **建议**：`entry.signature`（与 `entry.archive` 配套的那个签名）优先；或 `stored = imported[id]?.takeIf { it.manifest.profile == profile.id && it.manifest.sha256 == entry.sha256 }`；并补一条“旧 profile 导入记录存在时随包 optional 仍可安装”的测试。

### m2. `PackageCatalog` 未校验 build.json 的 protocol/默认包齐全（与 macOS 不一致）

- `PackageArchives.kt:513-531` 只读 `artifacts`；`:544-590` 只校验每个条目 SHA/文件存在/manifest id/version/profile 与签名存在。**不校验** `build.json.protocol == 2`，也不要求 foundation+a5CLI 同时存在。macOS 侧 `package_bridge.py:133-147` 两者都校验（`:135-136` protocol/profile，`:146-147` 两个默认包必须齐）。
- 影响：未来 build.json 升协议或默认包缺失时，Android 会静默采用（缺包只会在 plan 时以 `not_imported` 暴露），与 macOS 行为不一致。
- **建议**：`PackageCatalog` 校验 `protocol==2` 且 `DEFAULT_PACKAGES` 全部命中，失败时报 `asset_invalid`。

### m3. 发布/回滚/支持文档口径不一致（清单只覆盖一部分）

- `release/RELEASE_NOTES_0.5.1_2026-12-07.md:3` “外发日期：2026-12-07”，但 `CLOUD_RELEASE_CHECKLIST_0.5.1_2026-12-07.md:4` 明确“尚未上传 GitHub / 尚未更新 raw fallback”、§2 仍是待执行步骤 → 时间态矛盾。
- 0.5.1 notes 缺 0.5.0 notes 那样的“## 升级 / 回滚”段（0.5.0 `:62-66` 有“0.4.1 仍可作为回退版本”）；本次唯一标题含 0.5.1 的回滚文档 `release/ROLLBACK_PLAN.md:1` 讲的是**历史 SDK 四包 0.5.1**（“Workbench 1.1.0-rc.1 / 四包0.5.1”，同文件 `:3` 明说历史），与 Workbench 0.5.1 App 无关，检索“0.5.1 回滚”会误读。
- `release/README.md:5-8` 仍写“当前公开版本 Workbench 0.4.0”；`CURRENT_STATE.md:3` 只有 0.5.0 段；`README.md:1` 顶部仍是 0.5.0。CLOUD_CHECKLIST:42 只列了 README/QUICKSTART/下载页，未列 release/README、CURRENT_STATE。
- 0.4.1 线上 APK 的处置口径不一：RELEASE_NOTES_0.5.1:57 “是否下架/标注由发布侧决定”，SUPPORT_ANDROID_INSTALL:67 “把该热修并入下一个版本（0.5.1 或 0.4.x 热修）”，CLOUD_CHECKLIST 无对应条目。
- **建议**：0.5.1 notes 改为“候选/待发布”并加升级/回滚段；把 `release/README.md`、`CURRENT_STATE.md` 加入 checklist；给 ROLLBACK_PLAN 改名（如 `ROLLBACK_PLAN_SDK_0.5.1_2026-11-24.md`）或加 top banner；统一 0.4.1 处置结论。

### m4. 支持记录未提 0.5.0 APK 前端其实是 0.4.1（用户视角的重要事实）

- `release/SUPPORT_ANDROID_INSTALL_2026-12-07.md:39` 只说“0.5.0 已包含两把公钥，所以 Bug B 在 0.5.0 不存在”；但该文档读者（粉丝）若升级到 0.5.0，拿到的是 0.4.1 前端（M3 证据），在线能力包面板并不在 APK 里。0.5.1 是本版**首次**把 0.5.0 前端真正打进 APK/DMG，但 0.5.1 notes 只提“0.5.1 技术预览”字样变化，未说明这一点。
- **建议**：在 0.5.1 notes / 支持记录补一句“0.5.0 的 Android 包因构建缓存问题实际带的是 0.4.1 前端，0.5.1 已修正为 0.5.x 前端（web 328983e6）”。

### m5. versionCode 手工递增，无构建期单调/唯一断言

- `build.gradle.kts:21` `versionCode = 202612071` 由人写。发布流程（M5）没有任何脚本断言新 versionCode > 线上版本；写错只会在覆盖安装时表现为降级失败。
- **建议**：CI/构建脚本读取 `dist/android/` 现有最高 versionCode 或使用日期+序列派生并断言大于旧值。

### m6. 1g 的 OK 文案声称“release + capability 双公钥”，实际每包只命中一把

- `build.sh:356` OK 文案 vs `:347-352` 的 `break`：photo-enhance 只由 capability 验过、devtools-ui 只由 release 验过（§10 实测），两个包各自只命中一把 key。文案“双公钥”容易让人以为“每个包都被两把验过”。
- **建议**：输出每个文件命中的 key 名，或统一为“已用 release/capability 任一公钥验过”。

---

## 5. Nit

1. **死代码**：`build.sh:339-341` 的 PEM 存在性检查在生产流程中永不触发（`build.sh:207-210` 已 fail、`:497` 已断言 APK 内含 7 个关键文件）；建议删除或改成 APK 内断言（并入 M2 处理）。
2. **测试名固化坏行为**：`PackageDefaultsInstallTest.kt:64` 用例名 “stored import signature is used before the bundled entry” 把 m1 的 `stored` 优先当作规范；若采纳 m1 修复应改名/改期望。
3. **安全常量位置**：`PackagePlanner.kt:16` `DEFAULT_PACKAGES` 是“哪些包允许免签安装”的安全边界，却放在 UI 语义的 planner 里，且与 `PackageCatalog` 的前缀选择器（`PackageArchives.kt:534-542`）、`build.sh` 的打包名单三处重复；新增默认包时若漏改一处，会以“能力包缺少签名”形式静默失败（方向安全但难排障）。建议由 catalog 的 build.json 显式声明 `unsigned_defaults`，代码只读一处。
4. **启动脚本 label 陈旧**：`workbench/Start-Camera.command:16` “0.4 技术预览 · 2026-11-29”、`Start-Offline.command:10` “0.4 技术预览 · 模拟设备”、`local-server.mjs:33` 默认 label “0.4.0 · 2026-12-01”。DMG 内 App 用自己的 label（`AppDelegate.swift:43` “<version> macOS 应用版”），不受影响；但源码启动路径的页面标识与 0.5.1 不一致。
5. **错误文案复用**：`PackageService.kt:339` 在“随包 optional 条目 + 存在旧导入记录”场景也会说“请重新导入能力包”（m1 的误导来源）；建议按 `entry.bundled` 区分文案。

---

## 6. 重点审查项逐条结论

### 6.1 `PackageService.installSignature()` 免签边界是否可被滥用

判定逻辑（`PackageService.kt:417-429`）：`stored?.signature ?: entry.signature` 非空 → 验；否则只有 `stored == null && entry.bundled && id ∈ DEFAULT_PACKAGES` 才允许 `null`。逐项核对：

| 滥用路径 | 结论 | 依据 |
|---|---|---|
| stored 导入覆盖默认包 | **不可利用** | `available()` 只把 `OPTIONAL_PACKAGES` 的导入并入结果（`:81-83`），foundation/a5CLI 的 `entry` 永远来自 assets；即使 app 私有目录存在同 id 记录，走到的也是 `verifySignature(entry.archive=随包件, stored.signature)` → 必然失败（DoS，见 m1） |
| 非默认 id 无签名 | **被拒** | `id in DEFAULT_PACKAGES` 不成立 → `throw import_invalid` |
| profile 不匹配 | **不可利用**（DoS 见 m1） | catalog `loadEntries` 跳过错 profile（`PackageArchives.kt:572-573`）；导入时 `manifestOf` 直接拒绝错 profile（`:348-351`） |
| 可选包缺签名 | **fail-closed** | `PackageCatalog.loadEntries:578-586` 缺 `.sig` asset 直接 `500 asset_invalid`；构建侧 `build.sh:295-306` 只复制 `.tar.gz + .sig` 成对的包，缺签名包不会进 APK |
| catalog 资源被替换 | **只防损坏、不防签名者** | `loadEntries:559-561` 用 build.json 现算值比对；build.json 也是构建时现算（`build.sh:262-289`），无签名 → 与 B1/M2 合并 |
| 归档内容与签名错配 | **被拒** | `apply` 用的是 `entry.archive`（随包 assets 或 imports 里 `<sha>.tar.gz`），签名来自 `stored`/`entry`；不匹配即 `verifySignature` 失败 |
| 设备侧二次校验 | **不存在** | `foundation/host/packages.py:164-190` 无签名校验；app 端是唯一闸门 |

结论：**代码边界本身没有被绕过的路径**；真正的问题是这条免签路径的信任根是一把 debug keystore（B1），以及它与 macOS `verifyDefaults` 的不对等（M2）。

### 6.2 `PackagePlanner.DEFAULT_PACKAGES` 与 installTarget/依赖的组合漏洞

- `DEFAULT_PACKAGES` 唯一使用点是 `installSignature`（grep 全仓确认），**不参与** plan/依赖/存储计算，所以没有“默认包身份影响依赖解析”的组合面。
- `installTarget`（`PackagePlanner.kt:75-151`）与 macOS `Workbench.plan`（`package_bridge.py:172-252`）逐条对照：自动补 foundation（`:104-108` vs py `:206-208`）、foundation 0.5.x 升级时强制把 <0.5.0 的 cohort 一起升级（`:110-129` vs py `:209-215`）、devtools-ui 需要 photo-enhance≥0.4.1（`:130-148` vs py `:216-219`）、卸载 foundation 前置检查（`:166-172` vs py `:232-233`）、fingerprint=available sha（`PackageService.kt:233-237` vs py `:235`）。**未发现组合漏洞**；“全新 Root 首装（installed 空）”的几种勾选组合（仅 foundation / 仅 optional / 全选）推导均得到 macOS 相同的 after 版本图，且 foundation 走免签路径是本次要修的目标行为。
- 风险仅在可维护性：三处重复的“哪些是默认包/可选包”知识（planner 常量、catalog 前缀选择器、build.sh 打包名单），见 Nit 3。

### 6.3 `build.sh` 1g 六问

| 检查点 | 结论 |
|---|---|
| 两把公钥存在性 | 有效但**是死代码**（1e 已保证，构建后 `:497` 已断言 APK 内含；M2） |
| openssl 验签正确性 | OpenSSL ≥3 下正确：photo-enhance←capability、devtools-ui←release 各命中一把；篡改 sig 会 fail（§10） |
| 失败是否真能 fail | 能（`fail()` → exit 1），但**原厂 macOS 会把合法签名判失败**（LibreSSL 无 Ed25519，M1） |
| 无 openssl 环境 | 只告警、**跳过**，门禁静默失效（M1） |
| 相对路径 | 无问题：`A5_PACKAGE_DIR`/`A5_HOST_DIR` 均来自 `SCRIPT_DIR` 绝对路径，命令全程加引号 |
| 空 glob / 缺 optional 目录 | 跳过并**仍打印 OK**（M1），不会误报失败，但给出虚假保证 |

### 6.4 版本与前端

- `build.gradle.kts:21-22`：versionCode 202612071 > 0.5.0 的 202612070，versionName 0.5.1；APK aapt 实测一致。
- `WorkbenchBuild.kt:10-11`：VERSION/LABEL 均 0.5.1；`WorkbenchServer.kt:150` 用 LABEL 替换 index.html 占位符，`:298` 用 VERSION 作为 `app_version`。
- `workbench/web/index.html:76`：“0.5.1 技术预览”；APK 内 assets/web/index.html 实测含该串，0.5.0 APK 内是“0.4 技术预览”（M3 证据）。
- `web_dist_sha256`：源→`dist/web-dist`→APK→DMG 四方一致 `328983e6…`（重算见 §10）；`verify-release.mjs:922-924` 的 `cross.web_dist` pass。**影响**：只要 `dist/web-dist` 未重建，期望值就跟着错误产物走（M3），这是 0.5.0 踩过的坑；0.5.1 已对齐，但流程上没有防复发机制。

### 6.5 测试覆盖

- 244 项属实（21:49 的 test-results 汇总），0 fail/error/skip；新增 5 项确为 helper 单测。
- 新逻辑的真实覆盖：双公钥验签有真实资产用例（`PackageImportTest.kt:187-227`，2 项，条件跳过但本轮资产在、实际执行）；`build.sh` 1g **零测试**（shell 逻辑无测试）；`apply()` **零端到端测试**（M4）。
- 结论：**“244 项”数字真实，但不能据此认为 0.5.1 的安装路径被覆盖**；PackageDefaultsInstallTest 确实“只测 helper、没测 apply()”。

### 6.6 发布/回滚文档一致性

- 通过：CHANGELOG 0.5.1 节的 244 tests、DMG/APK SHA、web hash、cloud 17/17 均实测可复现；checklist 的 catalog/sig/SHA256SUMS/两包 SHA 全部与 `dist/cloud-0.5.1/` 一致，三者用 `tools/verify-capability.mjs` 全 PASS；checklist 未上传/未刷新 raw 的状态与当前 `capability-catalog/v1/catalog.json`（仍是 `594fcd37…` 的 0.5.0 catalog）一致。
- 不一致项：见 m3/m4（外发日期、缺升级/回滚段、release/README 与 CURRENT_STATE 未更新、ROLLBACK_PLAN 命名冲突、0.4.1 处置口径）。

---

## 7. 对 macOS 0.5.1 构建的具体建议

1. **复现命令**（与 `release/MACOS_0.5.1_VALIDATION_2026-12-07.md:3` 一致）：
   ```sh
   A5_VERSION=0.5.1 A5_RELEASE_DATE=2026-12-07 ./workbench/macos/build.sh
   # 预期产物：dist/macos/Action5-Workbench-0.5.1-2026-12-07-macOS.dmg
   # 预期 SHA-256：680c8edf840320e841881350ec581f650353f403aca693933c0b1e9bb521ccce
   ```
2. **构建前先重建共享前端**，否则 `dist/web-dist` 的期望值不可信（M3）：
   ```sh
   node workbench/build-web-dist.mjs   # 必须得到 web_dist_sha256=328983e6…
   node workbench/verify-release.mjs --apk dist/android/Action5Workbench-0.5.1-2026-12-07-public.apk \
        --dmg dist/macos/Action5-Workbench-0.5.1-2026-12-07-macOS.dmg --web-dist dist/web-dist
   # 期望 pass=20 warn=4 fail=0，且 expected.web_dist / cross.web_dist 均 pass
   ```
3. **构建后可复算 DMG 内 App 的 web 哈希**（本次已验证 328983e6）：`hdiutil attach -nobrowse -readonly` 后读 `Action 5 Workbench.app/Contents/Resources/Action5-Workbench/dist/web-dist/manifest.json`，与 `dist/web-dist/manifest.json` 比对；不要只看 verify 的 pass（它比对的是 `dist/web-dist`，见 M3）。
4. **Android 侧 0.5.1 构建需要 OpenSSL 3**（M1）：先确认 `openssl pkeyutl -help | grep -- -rawin` 有输出；否则 `PATH` 会命中 `/usr/bin/openssl`（LibreSSL）导致 1g 误判签名无效而中止。发布记录/checklist 应写明这条依赖（Homebrew openssl 或改用 node 验签）。
5. **macOS 默认包验签依赖 `dist/workbench-acceptance/build.json.sig`**（App 内 `verifyDefaults`，`local-server.mjs:107/379`）：本次实测该签名与两个默认包 `.sig` 都能被 `workbench/release-public.pem` 验过；发布前若重建了默认包而 release 私钥不在本机，App 会 fail-closed 起不来——重建默认包前先确认签名能力，否则沿用现有已签归档。
6. **发布前检查项**（建议加入 checklist）：`release/README.md`/`CURRENT_STATE.md`/`README.md` 更新到 0.5.1；0.5.1 notes 增加“升级/回滚”段；`apksigner --print-certs` 与 0.4.1/0.5.0 比对（本次一致）；`sha256sum` 与 checklist 表逐行核对（本次一致）。

## 8. 对真机测试的具体建议（0.5.1 未接设备，以下为建议矩阵）

前提：只用实验机（`0799FF23`），日用机不动；遵守 AGENTS.md 红线（不触发 snapshot、录制前设 profile）；0.5.1 的验收范围应是“App 侧包生命周期”，不做 Phase B/EDL 写入。

1. **全新 Root 首装（本次修复的靶心）**：清空相机包目录（或恢复到 installed 为空）→ 浏览器安装页一次勾选 foundation+a5CLI+photo-enhance+devtools-ui → 期望：**不再出现** `能力包缺少签名：foundation` / `随包能力包验签失败`；`/api/state` 的 installed 四包版本为 foundation 0.4.2 / a5CLI 0.4.0 / photo-enhance 0.4.4 / devtools-ui 0.4.0；相机端 `packages.state()` 回读一致，服务 active。
2. **覆盖升级**：0.4.1（或 0.4.0）APK → 0.5.1 覆盖安装（不卸载）→ 首装同样的四包组合；验证 app 私有 imports 未丢失、包状态保留。
3. **组合**：仅选 foundation、仅选 photo-enhance（验证 installTarget 自动补 foundation）、先装 foundation 再单装 a5CLI；每种都要看 plan 的 before/after 与设备回读。
4. **负向**：把一个错误 profile/篡改的 `.tar.gz + .sig` 通过导入通道塞进 app 私有的 `files/imports`（或伪造同 id 记录）→ 验证随包 optional 仍可安装（覆盖 m1 修复后行为；未修复时预期失败，作为已知问题记录）。
5. **在线能力包**：发布 v0.5.1 Release 后，在 0.5.1 APK 上跑 `/api/cloud/check` → `cloud/import photo-enhance` → **安装**（0.5.0 真机只做到 import）；再测断网/404/过期 catalog 回退。
6. **卸载/回退/中断**：photo-enhance 卸载→重装；整组回退（foundation 依赖链）；安装中断后 `恢复中断操作` 一次成功。
7. **macOS 0.5.1 同机**：用 DMG 对同一相机做安装/卸载/回退，与 Android 结果对照（同一 web-dist、同一包字节）。
8. **记录**：每步保留 `/api/state` JSON、错误 JSON、诊断导出、相机端包目录回读；真机证据按项目习惯落到 `action5/notes/evidence/`。

## 9. 未覆盖风险

1. **真机零验证**：0.5.1 的 `installSignature` 改动与 244 项 JVM 都不接触真实 ADB/相机；apply→device.operation 的端到端行为只能在真机确认（M4）。
2. **固件基线单一**：扩展链只在 01.06.01.04 验收；01.05.03.20 现场已触发 `abl_stock_mismatch`（SUPPORT_ABL_BASELINE），0.5.1 未改变该边界。
3. **profile 变更后的导入兼容**：m1 的定时炸弹；下一次固件/profile 变更前必须有端到端测试。
4. **两平台默认包失败模式不对称**：macOS 缺少/损坏默认包签名会启动即失败（fail-closed）；Android 只靠 APK 签名（B1/M2），本版没有补齐。
5. **在线 catalog 未发布**：raw fallback 仍指向 0.5.0；发布后若 v0.5.1 Release 资产（catalog+sig+两包+sig+SHA256SUMS）不全，`releases/latest/download/catalog.json` 会 404/不一致；catalog 无 `min_workbench` 字段（checklist:51 已记）。
6. **0.4.1 线上包**：仍带 A/B 两个 bug，且其 APK 前端为 0.4.1 前端（正常）；下架/标注决策仍未落地。
7. **build 可复现性**：无 CI；1g 依赖本机 OpenSSL 3；`dist/` 未纳入版本控制，默认包/可选包的来源目录可被本机任意修改（M2）。
8. **debug keystore 安全**：`~/.android/debug.keystore` 口令为默认 `android`，是 B1 的根因；未做密钥托管/轮换方案。

## 10. 已核验通过项（正向证据）

| 检查 | 结果 |
|---|---|
| JVM 全量 | 244 tests / 0 failures / 0 errors / 0 skipped（`TEST-*.xml` 汇总，含 PackageDefaultsInstallTest 5 项） |
| 随包签名矩阵 | photo-enhance→capability ✅、devtools-ui→release ✅（`openssl pkeyutl` 与 `tools/verify-capability.mjs` 双工具一致） |
| APK 内 catalog | 4 个 `.a5pkg` SHA-256 与 APK `build.json` 全部一致；两把 PEM 与仓库 `workbench/*.pem` 哈希一致；无 `build.json.sig` |
| 云端资产 | catalog `2f8bcb2e…`、`catalog.json.sig` `271a44f9…`、SHA256SUMS `488a6b6d…`、两包 SHA 均与 checklist 表一致；catalog 由 capability key 验签 PASS；raw fallback 仍 0.5.0（594fcd37…）符合“未发布”状态 |
| Node cloud 测试 | 17/17 pass（`node --test workbench/cloud-catalog.test.mjs workbench/cloud-source.test.mjs`） |
| 双平台一致 | APK 与 DMG 的 web 同为 `328983e6…`、contract 1、版本 0.5.1；从现源重算 web-dist 得到同一 hash；`verify-0.5.1.json` pass=20 warn=4 fail=0 |
| APK 身份 | versionName 0.5.1 / versionCode 202612071；证书 SHA-1 `992ef2b7…` 与 0.4.0/0.4.1/0.5.0 相同（可覆盖安装） |
| 0.5.1 相对 0.5.0 的 diff | 8 文件 84+/15-，与任务描述一致；无隐藏的第三处签名放行 |

---

*报告结束。审计过程未修改仓库内除本文件以外的任何文件；未执行发布；未连接设备。*
