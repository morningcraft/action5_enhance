> **2026-12-02 后续更新**：本文件保留 CP6 阶段历史；当前公开版本为 **Workbench 0.4.0**（外发日期 2026-12-01），见 [OPEN_SOURCE_RELEASE_0.4.0_2026-12-02.md](OPEN_SOURCE_RELEASE_0.4.0_2026-12-02.md) 和 GitHub `v0.4.0` Release。下文 CP5/CP6 路径与哈希属于当时阶段，不再是当前交付物。

# Action 5 Workbench · CP6 双平台发布说明（2026-12-02）

状态：**收口草稿（未公开发布、未上传网络）。** 本说明对应仓库 `action5_enhance`
工作树（CP5A 提交 `439d78d`，CP5B 进行中）与 `dist/` 目录内的本地产物。
许可与分发边界见 [OPEN_SOURCE_LICENSE_INVENTORY_2026-12-02.md](OPEN_SOURCE_LICENSE_INVENTORY_2026-12-02.md)。

工作台是**非官方**本地维护工具，与 DJI 无隶属关系；不含厂商固件镜像、原厂 ABL 或任何人
的 userdata。刷机/EDL 有变砖风险，只在实验机上操作，日用机不要使用本工具写入。

---

## 1. 发布范围

| 平台 | 产物 | 形态 | 最低系统 | 状态 |
| --- | --- | --- | --- | --- |
| macOS（Apple Silicon） | `dist/macos/Action5-Workbench-2026-12-01-macOS.dmg` | `.app` + DMG（内置 Node/Python/adb/libusb） | macOS 13+，arm64（不支持 Intel） | 本地产物可用；**web-dist 落后、需重建**；ad-hoc 未公证 |
| Android 手机/平板 | `dist/android/Action5Workbench-2026-12-01-cp5.apk` | 单 APK（Kotlin + WebView + USB Host） | Android 8.0（API 26）+，targetSdk 35 | CP5A 本地产物；**含不可分发 PoC 材料**、debug 签名；CP5B 未接 |
| 历史对照 | `dist/android/Action5Workbench-2026-12-01-cp4.apk` | CP4 EDL 写入/二次 Root 验收版 | 同上 | 仅留档，不用于发布 |

- **一套共享前端**：`workbench/web` → `dist/web-dist`（确定性构建，manifest 绑定
  `web_dist_sha256`），macOS/Android 两个壳加载同一份字节。
- **同一 API 合约**：`workbench/contract.json` v1，15 个 capability / 23 条路由；
  双平台以 capability 驱动显隐，不嗅探平台。
- 功能范围：设备/9008 识别、EDL 只读备份、EDL 写入与二次 Root、Root ADB 验收、能力包
  导入/安装/回退（macOS）、诊断导出、退出管理。Android 端包生命周期（CP5B）**尚未完成**。

### 1.1 完成度（CP0–CP6）

| 工作包 | 状态 | 说明 |
| --- | --- | --- |
| CP0 共享合约/前端 | ✅ 完成 | contract v1；`/api/capabilities`、`/api/diagnostics`；前端 capability gating；web-dist hash |
| CP1 macOS DMG | ✅ 完成（构建/自测） | Swift App 壳 + WKWebView，内置运行时，退出清理；58 项 smoke 断言 |
| CP2 Android 壳/USB | ✅ 完成 + 真机 | Xiaomi 14 真机识别普通 USB/9008；页面同前端 |
| CP3 Android EDL 只读 | ✅ 完成 + 真机 | Sahara/Firehose、6 LUN GPT、devinfo/abl 双读校验、SHA-256、reset |
| CP4 Android EDL 写入/Root | ✅ 完成 + 真机 | D1 devinfo + 候选 ABL 两槽、空写自检、回读、reset；Mac ADB 复核 root/engineering |
| CP5A Android ADB Root 验收 | ✅ 完成 + 真机 | 原生 ADB client；修正 ADB 线格式（payload 字节和、分写 header/payload、OPEN NUL 结尾、无 ZLP）后真机 200/0.12s；154 项 JVM 测试 |
| CP5B Android 包生命周期 | ⏳ 进行中（截止 06:30） | 包导入/计划/安装/卸载/回退/恢复未接；Android `packageImport/packageInstall=false`，扩展包页隐藏 |
| CP6 双平台发布/开源收口 | ⏳ 本轮 | 发布说明、许可清单、校验脚本、校验和清单；公开构建仍有 P0 项（见 §5） |

---

## 2. 当前产物与校验值（2026-12-02 02:39 CST 快照）

> **临时性说明**：CP5B 完成后会重建 APK；macOS DMG 必须用当前 `dist/web-dist` 重建。
> 因此下表中的 APK/DMG SHA-256 与内置 web hash **是当前本地快照，不是最终发布值**。
> 重建后运行 `node workbench/verify-release.mjs --emit-manifest …` 更新清单即可。

### 2.1 共享前端 `dist/web-dist`（当前源）

| 项 | 值 |
| --- | --- |
| contract_version | `1` |
| **web_dist_sha256** | `8f629c78ab8c24d6cc1ceba596451194328146c597d33cb9dc3d2d6543270b5b` |
| app.js | `6690faef22a2fdb87f2fe70f7713772e69c41318cb1cc288979ae03b66e7a538`（65,644 B） |
| index.html | `c32802a909a77e8862d76101aaf8fd52ff7f8835d1c858745a4e75d5deee6a04`（18,780 B） |
| style.css | `9a8a1778f325d3e50dd1591c959392d11b034893f14c11b280560fd7aff359b5`（41,131 B） |

### 2.2 平台产物

| 产物 | 字节数 | SHA-256 | 内置 web_dist_sha256 | 内置 contract | 签名 |
| --- | --- | --- | --- | --- | --- |
| `dist/macos/Action5-Workbench-2026-12-01-macOS.dmg` | 105,853,459 | `80693acee4a3e37940918b98c8e78a804692dc749ba3c19a8e03292e74763df1` | `1cdbb47415a2f99d40d93bfcc7207988477a8a69d101f3b5e0b25996b50cc836` ⚠️ 旧 | 20 路由 / 13 capability ⚠️ 旧 | App + DMG 均 ad-hoc；无 TeamIdentifier；未公证 |
| `dist/android/Action5Workbench-2026-12-01-cp5.apk` | 2,233,480 | `8b355402af6636391277f71042423f8b118e727ab7e6c38b3cd929f4a0a2c785` | `8f629c78ab8c24d6cc1ceba596451194328146c597d33cb9dc3d2d6543270b5b` | 23 路由 / 15 capability（源码表一致） | Android Debug（CN=`Android Debug`，v2；证书 SHA-256 `c6136fea6a4841059dcbc3cddd37a7dd803d4f0bbb7516bac541aa889ae40ea2`） |
| `dist/android/Action5Workbench-2026-12-01-cp4.apk`（历史） | 2,019,033 | `0f2a8ae3f14306530d8d34cb8b4073ca4d9f63a2b89aae33eb326464ca6c65d6` | `46bd4b0741d7dc5c6b405cbbd402c6b5aef0ce614e9ccb915f7d2b4668beade8` | contract v1；dex 路由 22/23（缺 CP5A 新增的 `/api/adb/verify`） | Android Debug |

- DMG 内 App：`com.action5.workbench`，`CFBundleShortVersionString=2026-12-01`，
  `CFBundleVersion=1`，`LSMinimumSystemVersion=13.0`；DMG 内容为 App + `/Applications` 链接 +
  `开始使用.md`（本次扫描 3,542 个文件，未发现镜像/ABL/devinfo/userdata）。
- APK：`dev.action5.workbench`，`versionCode=20261201`、`versionName=2026-12-01`，
  minSdk 26 / targetSdk 35；内置 `assets/web/*` 与 `assets/edl/`（后者为 PoC 材料，见 §5）。
- DMG 内置运行时（`dist/macos/BUILD-INFO.txt`）：Node **v22.22.0**、Python **3.12.16**、
  adb **37.0.1**、PyUSB **1.3.1**（libusb backend）、`edlclient=missing`（PyPI 无该包名）。

---

## 3. 安装与校验

### 3.1 macOS DMG

```sh
cd /path/to/action5_enhance
shasum -a 256 dist/macos/Action5-Workbench-2026-12-01-macOS.dmg
hdiutil verify dist/macos/Action5-Workbench-2026-12-01-macOS.dmg
codesign --verify --deep --strict "dist/macos/Action5 Workbench.app"
codesign -dv --verbose=2 "dist/macos/Action5 Workbench.app"   # 期望 Signature=adhoc, TeamIdentifier=not set
spctl -a -t exec -vv "dist/macos/Action5 Workbench.app"       # ad-hoc 未公证：期望 rejected
```

- 打开 DMG，把 `Action 5 Workbench.app` 拖入「应用程序」；首次打开如被 Gatekeeper 拦截，
  右键 →「打开」或「系统设置 → 隐私与安全性 → 仍要打开」。
- 校验 DMG 内前端 hash：挂载后读
  `Action 5 Workbench.app/Contents/Resources/Action5-Workbench/dist/web-dist/manifest.json`
  的 `web_dist_sha256`，应与 §2.1 一致（当前 DMG 为旧值，重建后一致）。

### 3.2 Android APK

```sh
export JAVA_HOME=/Users/raven/tools/jdk-21.0.12.1+1/Contents/Home
export ANDROID_HOME=/Users/raven/dev/FG2508WB-connect/research/private/tools/runtime/android-sdk
shasum -a 256 dist/android/Action5Workbench-2026-12-01-cp5.apk
"$ANDROID_HOME/build-tools/35.0.0/apksigner" verify --print-certs -v dist/android/Action5Workbench-2026-12-01-cp5.apk
"$ANDROID_HOME/build-tools/35.0.0/aapt" dump badging dist/android/Action5Workbench-2026-12-01-cp5.apk | head
unzip -p dist/android/Action5Workbench-2026-12-01-cp5.apk assets/web/manifest.json
```

- 当前 APK 为 debug 签名，仅用于内部安装验证（`adb install -r`）；公开分发前必须换 release
  签名并移除 PoC 材料（§5）。
- 手机端要求 Android 8.0+；Android App 通过 USB Host 直连相机，不需要手机 root。

### 3.3 一键结构校验（推荐）

```sh
node workbench/verify-release.mjs \
  --report dist/release-notes/2026-12-02/verify-report.json
# 退出码 0 = 无 fail；1 = 有 fail（当前基线会有 fail，见 §5）
```

脚本逐项核对：产物 SHA-256/大小；APK 的 `assets/web/manifest.json` 与 DMG 内
`dist/web-dist/manifest.json` 逐文件哈希和聚合 `web_dist_sha256`；双平台同 hash /
同 contract_version / 同版本号；DMG 内置 `contract.json` 与仓库一致性；APK dex 路由覆盖；
APK（apksigner）与 DMG（codesign/spctl）签名状态；是否夹带 loader/ABL/镜像等不可分发材料；
`--check-manifest` 与发布清单比对。APK 重建后重跑即可刷新清单。

---

## 4. 已知限制与风险

1. **macOS 签名**：ad-hoc 签名、无 Developer ID、无 hardened runtime、未 notarize/staple，
   TeamIdentifier 为空；联网下载后可能被 Gatekeeper 拦截，需右键打开。**待用户确认是否申请
   Apple Developer ID + 公证**。
2. **Android 签名**：debug 签名（`CN=Android Debug`），不可用于公开分发；正式 release keystore
   尚未生成/保管。
3. **本地 APK 含不可分发 PoC 材料**：`assets/edl/RedMagicCommon_8Gen2_devprg`（Qualcomm 签名
   Firehose loader，1,768,340 B）与 `assets/edl/self-built-abl-2026-11-30.img`（本地自建候选
   ABL，1,048,576 B）。二者**禁止公开分发**；公开构建必须移除或改为用户自备导入。DMG 已扫描
   不含此类材料。
4. **DMG 落后于共享前端**：DMG 内置 `web_dist_sha256=1cdbb474…` 与 20 路由/13 capability，
   当前源为 `8f629c78…` 与 23 路由/15 capability。CP6 要求双平台同 hash，故 **DMG 必须用当前
   前端重建**后才可发布（重建脚本 `workbench/macos/build.sh`，本轮未执行、未改脚本）。
5. **EDL 写入风险**：写 devinfo/ABL 有变砖风险；只支持已验证 profile
   `ac204-b4deabe-5.15.123-ab602`；候选 ABL 非官方 ABL（PH2 ECDSA 未重签），行为不外推到其他
   固件/机型；必须在实验机操作并先只读备份。
6. **Android ADB/包管理状态**：CP5A 原生 ADB Root 验收已真机通过（修正 ADB 线格式后，
   `uid=0(root)`、engineering/secure_debug、三服务 active，约 0.12 s）；**CP5B 包导入/安装/
   卸载/回退尚未实现**，Android `packageImport/packageInstall=false`，扩展包页隐藏。
7. **edlclient 缺失**：PyPI 无 `edlclient` 包，DMG 内 Python 只有 pyusb；页面会提示缺少 EDL
   依赖，需用源码版工作台或用户自装。离线 fixture 不受影响。
8. **平台范围**：macOS 仅 Apple Silicon（arm64，macOS 13+）；Android 仅验证 Xiaomi 14 + 
   Action 5 Pro（`qcs8550_ac204`）；Intel Mac、Windows、其他机型不在支持范围。
9. **构建可复现性**：CP4 曾验证 clean build 两次同 SHA-256；当前 CP5 APK 在 CP5A 提交与前端更新后
   重建，SHA-256 与 CP5 文档记录值不同（2,050,221 B → 2,233,480 B），属预期（前端与代码变化），
   正式发布需重新做可复现性记录。
10. **未做网络发布**：本轮只生成本地文档/清单/校验报告，没有上传任何服务器或发布页。

---

## 5. 公开发布前必须关闭（CP6 blockers）

| # | 阻塞项 | 当前状态 | 关闭判据 |
| --- | --- | --- | --- |
| B1 | DMG 用当前 web-dist 重建 | ❌ 旧 hash `1cdbb474…` | 重建后 DMG 内 web hash = `8f629c78…`（或重建时的最新值），contract 23 路由/15 capability；`verify-release.mjs` 对应项 pass |
| B2 | APK 移除 loader/候选 ABL 或改用户导入 | ❌ 当前 APK 含两文件 | `verify-release.mjs` 的 `apk.public_materials` pass；APK 内无 `assets/edl/*` 私有材料 |
| B3 | CP5B 包生命周期 | ⏳ 进行中 | Android `packageImport/packageInstall` 与合约一致；APK 重建并通过 154+ 测试 |
| B4 | 正式签名决策 | ❌ debug + ad-hoc | 用户确认 U2/U3；Android release keystore、macOS Developer ID/公证（或明确技术预览声明） |
| B5 | 第三方/项目许可文本随包 | ❌ 缺 adb NOTICE、Kotlin 许可、项目 LICENSE/NOTICE、能力包许可文本 | 按许可清单 §6 P0-2/3/4 补齐并在 DMG/APK 内可查 |
| B6 | 内置能力包源码可获取（GPL） | ❌ DMG 未附源码 | 发布页/随包提供 `capabilities/**` 源码归档与 `REPRODUCE.md` |
| B7 | 双平台一致校验 | ❌ 当前 DMG/APK web hash 不同 | `workbench/verify-release.mjs` 退出码 0（warnings 按发布说明逐条接受） |

> 上述关闭后，发布说明中的“临时 hash”应替换为最终产物 SHA-256，并重新生成
> `dist/release-notes/2026-12-02/` 下的校验报告与发布清单。

---

## 6. 参考

- [开源许可清单（CP6）](OPEN_SOURCE_LICENSE_INVENTORY_2026-12-02.md)
- [共享合约 v1](../release/WORKBENCH_CONTRACT_V1_2026-12-01.md)
- [跨平台实施计划](WORKBENCH_CROSS_PLATFORM_IMPLEMENTATION_PLAN_2026-12-01.md)
- [CP1 macOS DMG](WORKBENCH_DMG_CP1_2026-12-01.md) · [CP3](WORKBENCH_ANDROID_CP3_2026-12-01.md) ·
  [CP4](WORKBENCH_ANDROID_CP4_2026-12-01.md) · [CP5A](WORKBENCH_ANDROID_CP5_2026-12-01.md)
- 校验脚本：[workbench/verify-release.mjs](../workbench/verify-release.mjs)
- 构建：`node workbench/build-web-dist.mjs`、`./workbench/macos/build.sh`、
  `cd workbench/android && ./build.sh`（本轮均只读，未执行）

---

## 最终发布快照（2026-12-02 03:35 更新，覆盖上文“临时 hash”）

### 发布产物

| 平台 | 文件 | 字节数 | SHA-256 | 内置 web_dist_sha256 | 说明 |
|---|---|---:|---|---|---|
| macOS | `dist/macos/Action5-Workbench-2026-12-01-macOS.dmg` | 105,854,833 | `c016d3396503a2387189d6e91c0ed0f37886e622d504cf56905d91483951d640` | `8f629c78ab8c24d6cc1ceba596451194328146c597d33cb9dc3d2d6543270b5b` | 已用当前前端重建；ad-hoc/未公证 |
| Android（公开） | `dist/android/Action5Workbench-2026-12-01-public.apk` | 1,469,859 | `f7d33b8bd08305f59437217a7118b0c00490463965d2d8a3ecf57f68781194e9` | 同上 | 已移除 loader/候选 ABL；debug 签名 |
| Android（本地 PoC） | `dist/android/Action5Workbench-2026-12-01-cp5b.apk` | 2,750,453 | `d31bb8934c22d02aa53df4d30ae0c88ce66b79325c7fc083765b17fca72499dd` | 同上 | 含 loader/候选 ABL，仅本地，禁止公开分发 |

### 门禁结果

`node workbench/verify-release.mjs --release-apk .../public.apk --dmg ...2026-12-01... --report ... --emit-manifest ...`

- pass=25，warn=5，fail=0，退出码 0；
- 双平台 `web_dist_sha256` 一致、contract_version 一致、版本号一致；
- 公开 APK 已无 `assets/edl/RedMagicCommon_8Gen2_devprg` / `self-built-abl-2026-11-30.img`；
- 剩余 warn：Android debug 签名、macOS ad-hoc/未公证、本地 PoC APK 材料（仅留档）。

### CP5B 真机状态

Android 包生命周期已真机通过（安装 foundation/a5CLI、可选包安装、工程开关、回滚、卸载全部回空），
终态 `installed={}`、`pending=false`、Root ADB/三服务 active；详见 `WORKBENCH_ANDROID_CP5B_2026-12-01.md`。
公开 APK 已安装验证 `/api/state` 与 `/api/adb/verify`；EDL 材料需用户后续导入。

---

## ABL 自取改造后最终快照（2026-12-02 09:15，覆盖上一节）

### 变化

- **Android 端**：APK 不再包含候选 ABL；`/api/edl/write` 在备份后从本机 stock `abl_a`（非 stock 时 `abl_b`）现场派生候选，再写两槽。
  结构解析/两条指令补丁/LZMA/FV/FFS/PH2 SHA-384 全部在手机端完成；loader 保留在 APK（按用户决定本地打包）。
- **PC 端**：`self-built-engineering-2026-12-01` 路线材料只剩 loader；EDL 备份后由 `foundation/prep/abl_derive.py` 现场派生；若两槽已是工程镜像，回退读取本机 Workbench 历史 session 的 stock 备份（仅限同序列号、SHA-256 固定的 stock）。
- **DMG 内置 EDL 依赖**：edlclient 3.62 + colorama 0.4.6 已随 Python 3.12 runtime 打包，导入检查通过；用户不需要另装 Python 依赖。
- 两端共享同一契约：stock SHA `c7e1b5c3…`、patched payload SHA `70d12636…`、输出 1 MiB、两条补丁 RVA `0x4a5e4/0x4a5f4`。
- **Android 真机自取写入已通过**（2026-12-02 11:32）：实验机两槽原为 `b5c0…`，App 从本机历史 stock 备份 `c7e1…` 现场派生 `0c1f…`，写两槽并回读校验，reset 后 Root 验收通过（uid=0、cmdline 符合、三个服务 active）。
- PC 端真机自取写入仍未验（需相机接 Mac 深刷线）。

### 发布产物（待真机验收）

| 平台 | 文件 | 字节数 | SHA-256 | 内置 web_dist_sha256 |
|---|---|---:|---|---|
| macOS | `dist/macos/Action5-Workbench-2026-12-01-macOS.dmg` | 106,543,990 | `0954e874b12f5d11b8c2eb138a9f0c186b189081ea3d5b06be5385dc6985a3a6` | `f66783bf45e8c3757d15e654817c94d803de524eda6b9f4b6f66df385523fecb` |
| Android | `dist/android/Action5Workbench-2026-12-01-public.apk` | 3,403,459 | `a3b90b8b9b101ab8fb9b6ba8683471b8dd21dc871c3ed5f543a9dc4f371dbe91` | 同上 |

- `workbench/verify-release.mjs`：**pass=20 / warn=4 / fail=0**（warn：Android debug、APK 内置 loader、macOS ad-hoc/未公证）。
- APK 已确认：含 loader，**不含** `self-built-abl-*` / `assets/edl/*.img`；含 `AblPatcher` + XZ LZMA。
- 真机验证前置：实验机两槽需恢复 stock `c7e1b5c3…`；否则按设计 `abl_stock_mismatch`，备份后中止、不写任何分区。
