# Action 5 Workbench 0.5.0 完整实施计划

状态：**Approved — Phase 1 execution started（评审通过；raw fallback 为 best-effort）**  
分支：`feat/cloud-catalog-github-20261205`  
基线：`main` / Workbench 0.4.1  
目标版本：**0.5.0**（0.5.1 只用于 0.5.0 发布后修复）  
日期：2026-12-05

> 本文是 0.5.0 的唯一执行计划。外部评审通过前不开始功能实现。  
> 本版已针对评审的 P0-1..P0-4、P1-1..P1-10 做明确决策；见 §0。

## 0. 评审问题处理决定

| 评审问题 | 决定 |
|---|---|
| P0-1 默认 catalog 无发布路径 | **不使用 GitHub Pages**（当前未启用）。默认 catalog 使用 **Release 资产**：`releases/latest/download/catalog.json`；同时在 `main` 提交 raw fallback。Release 必须附 catalog + sig；raw 发布作为 REL-06。 |
| P0-2 a5CLI 签名/布局 | 已用本机 release 私钥签名测试数据并用 `capability-release-public.pem` 验证通过（2026-12-05）。a5CLI 采用**版本化布局**：0.4.0 用 `CLI_LEGACY`，0.4.1 用 `CLI_041`；旧包必须仍可加载。 |
| P0-3 重定向 | Node `redirect:"manual"`；Android `setInstanceFollowRedirects(false)`；逐跳校验，最多 3 跳。 |
| P0-4 url/urls | `urls[]` 为权威字段；`url` 为可选兼容字段。生成器同时输出两者（`url` = 第一个 URL）；解析器优先 `urls`，没有 `urls` 时回退 `url`。每个 URL 独立校验。 |
| P1-1 R2 | **可选镜像**，不是 0.5.0 发布 gate；本地 fixture 必测镜像顺序，真实 R2 公网校验为可选。`download.morningcraft.cc` 不是默认依赖。 |
| P1-2 contract/UI | 新增 `CON-01`，同步 `contract.json`、`WorkbenchContract.kt`、`web/app.js` 和能力标记。 |
| P1-3 包大小 | 在线下载与导入统一 **16 MiB**（`MAX_ARCHIVE`），catalog 最大 256 KiB；不提高到 64 MiB。 |
| P1-4 缓存/离线 | 增加原子缓存、重启验签、损坏/只剩单文件回退、过期/紧急撤销测试。 |
| P1-5 安装失败 | 测试矩阵加入导入成功但安装失败、安装中断、旧版本保留、0.5.0 回退。 |
| P1-6 共享 fixture | 新增 `tests/fixtures/cloud-catalog/`，Node/Kotlin 共用；fixture 使用独立测试密钥。 |
| P1-7 Release 颗粒度 | REL 拆成资产清单、catalog 生成、签名、draft Release、上传、raw 发布、R2、公网复核。 |
| P1-8 Phase 依赖 | Phase 2 只生成 **fixture catalog**；最终 catalog 必须在 PKG-01/02 后重新生成。 |
| P1-9 “全部关闭” | 改为“关闭或用户明确接受的例外”；增加例外登记表，不把硬件/证书问题伪装成已修复。 |
| P1-10 公证 | 当前钥匙串只有 `WE Development`，没有 Developer ID。0.5.0 按“未公证”发布并在 release notes 明确；不阻塞核心功能，不算已关闭。 |
| 新 P0：a5CLI ID 大小写 | catalog 保留真实 `a5CLI` ID；Node/Kotlin ID 正则放宽为大小写混合并保持精确匹配；所有比较/映射使用 exact id，不归一化。 |
| P1-1 R2 矛盾 | `--mirror-base` 可选；无 R2 凭据时 catalog 只写 Release URL；本地 fixture 镜像必测，真实 R2 可选。 |
| P1-2 相对 URL | 生产 GitHub catalog 只允许绝对 URL；相对 `url` 仅为历史 fixture/兼容解析，不用于 Release。 |
| P1-3 §10 未决 | 四个问题已决策，§10 改为“已确认决策”，不再保留待确认项。 |
| P1-4 REL-08 | 公网复核对 **四个包全部** 下载校验，不只一个。 |
| P1-5 EDL | 仅 Android 做只读 smoke；macOS 不适用；加入测试矩阵并记录证据。 |
| P1-6 网络安全 | 新增 `network_security_config.xml`：默认禁明文，仅 `127.0.0.1`/`localhost` 放行；WebView loopback 仍可用。 |
| P1-7 包签名 | Gate 0 key smoke 与真实 a5CLI tar.gz 构建/验签分开；PKG-01 验收要求真实包。 |
| P1-8 fixture | TEST-01 增加 `a5CLI` 大小写、0.4.0 `CLI_LEGACY`、0.4.1 `CLI_041`。 |
| P1-9 raw 权限 | main push 可用；REL-06 失败不阻塞 Release，但必须记录/重试；raw 不是默认唯一源。 |
| P1-10 例外登记 | §9 增加 owner/证据/release notes 位置；无登记不算关闭。 |

## 1. 目标

0.5.0 只做一件事：**让能力包版本检查与安装在 GitHub 上闭环，不依赖个人站，同时收口 0.4.1 遗留发布质量问题。**

用户结果：

- 打开工作台可检查在线能力包版本；
- 有更新时显示版本/来源/说明，用户确认后下载；
- 下载包经 SHA-256 + Ed25519 包签名验证，再走现有安装/卸载/回退；
- GitHub 不可达、限流、断网时使用本地随包能力；
- 默认运行时代码没有个人站 URL；
- Android 与 macOS 行为一致；
- APK/DMG/包/catalog 可复现、可校验、可回滚。

### 成功标准

1. 运行时代码/默认配置中 `packages.morningcraft.cc` 为 0 命中。
2. 默认 catalog 为 GitHub Release 资产；raw 为备用；无 `api.github.com` 轮询。
3. 签名错误、SHA 错误、过期 catalog、降级版本、非允许 host 全部拒绝。
4. Android/macOS 通过同一组测试 fixture。
5. 断网时启动、状态读取、本地安装不受影响。
6. 主源失败时按顺序尝试备用 catalog/镜像；本地包永远可用。
7. 发布后从公网下载 APK/DMG/包，SHA-256 与本地一致。
8. §9 的遗留项关闭，或登记为用户明确接受的例外。

## 2. 非目标

- 新相机功能、新 LUT 算法、新拍照/视频能力；
- UI 大改版/视觉重做；
- 账号、登录、云端用户体系；
- 个人站/个人域名作为默认依赖；
- Windows 客户端；
- `ui-render` 离屏 GUI 捕获（继续保持禁用）；
- 修改 EDL 写入算法/userdata 策略；
- 0.5.1。

## 3. 基线

### 3.1 已发布

- Workbench 0.4.1，GitHub `v0.4.1`，APK/DMG 已发布并校验；
- 能力包：Foundation 0.4.2、a5CLI 0.4.0、photo-enhance 0.4.4、devtools-ui 0.4.0；
- 前屏 GUI 健康恢复进入 0.4.1 camera lifecycle；
- Android 卸载/重装已通过；回退在修复前通过。

### 3.2 0.5 分支已有

commit `0ac4907` 导入：

- `workbench/cloud-catalog.mjs`：解析、签名验证、版本选择；
- `workbench/cloud-catalog.test.mjs`；
- Android `CloudCatalog.kt` + `CloudCatalogTest.kt`；
- `tools/build-cloud-catalog.py`。

这些是纯解析/策略层，无网络、无 UI、无安装接线。

### 3.3 现实约束

- GitHub Pages 未启用（API 404）；默认用 Release 资产 + raw fallback；
- catalog 解析器当前只接受相对 URL，需改；
- Android 已声明 `INTERNET`，但 `usesCleartextTraffic=true` 需收紧，同时保留 127.0.0.1；
- 现有导入器上限 16 MiB（`foundation/host/packages.py`、`PackageArchives.kt`、`WorkbenchServer.kt` 17 MiB body）；
- 当前没有 macOS Developer ID；只有 `WE Development`；
- 口袋 snapshot 是快门键 GPIO/IRQ 230 的硬件/机械问题，不是 0.5.0 软件修复项。

### 3.4 签名材料

- 0.5 catalog/新包身份：`~/.config/action5-enhance/signing/release-ed25519-v1`；公钥 `workbench/capability-release-public.pem`（SPKI SHA-256 `a3c603...`）；私钥本机 0600，不进 Git/CI；
- 旧包信任身份：`workbench/release-public.pem`（SPKI SHA-256 `a2c95f...`），现有 Foundation/photo-enhance/devtools-ui/a5CLI 0.4.0 的签名使用它；**私钥当前不在本机**；
- 0.5.0 客户端必须同时信任两把公钥：旧包继续用旧 key，新的 catalog 和 a5CLI 0.4.1 用 capability key；不能把旧包重新打包/换签名；
- 2026-12-05 已用 capability 私钥签测试数据并验证；真实 a5CLI 包构建仍是 Phase 4 验收项。

## 4. 架构

```text
GitHub Release (latest)
  └─ catalog.json + catalog.json.sig
       │
       ├─ raw.githubusercontent.com main fallback
       └─ optional R2 mirror
                │
                ▼
Workbench native server (Android/macOS)
  ├─ fetch catalog, verify signature BEFORE parse
  ├─ verify expiry, profile, package policy
  ├─ atomic cache (json+sig pair)
  ├─ download from urls[] with manual redirects
  ├─ verify SHA-256 + size + Ed25519 package signature
  ├─ match package manifest id/version/profile
  └─ import into existing PackageService (NO auto install)
                ▼
Shared web UI: 检查 / 有更新 / 下载 / 导入 / 现有安装确认
```

### 4.1 GitHub 源

默认 catalog（Release 资产）：

```text
https://github.com/morningcraft/action5_enhance/releases/latest/download/catalog.json
```

备用 catalog：

```text
https://raw.githubusercontent.com/morningcraft/action5_enhance/main/capability-catalog/v1/catalog.json
```

包：

```text
https://github.com/morningcraft/action5_enhance/releases/download/v0.5.0/<asset>
```

可选镜像：

```text
https://download.morningcraft.cc/action_enhance/0.5.0/<asset>
```

- Release 资产必须是每个 release 都附带的 `catalog.json` + `catalog.json.sig`；
- raw 只在 REL-06 发布，内容与 Release 资产字节一致；
- 不使用 GitHub Pages（当前未启用）；
- 不使用 `api.github.com` 做每次检查。

### 4.2 Catalog schema（schema 1 扩展）

```json
{
  "schema": 1,
  "profile": "ac204-b4deabe-5.15.123-ab602",
  "generated_at": "2026-12-05T00:00:00Z",
  "expires_at": "2027-01-04T00:00:00Z",
  "packages": [{
    "id": "photo-enhance",
    "version": "0.4.4",
    "requires": {"foundation": ">=0.4.1,<0.6.0"},
    "sha256": "<64 hex>",
    "signature": "<base64 Ed25519>",
    "size": 123456,
    "urls": [
      "https://github.com/morningcraft/action5_enhance/releases/download/v0.5.0/<asset>",
      "https://download.morningcraft.cc/action_enhance/0.5.0/<asset>"
    ],
    "url": "https://github.com/morningcraft/action5_enhance/releases/download/v0.5.0/<asset>",
    "notes": "optional"
  }]
}
```

规则：

- `urls` 权威，非空、最多 4 个；`url` 可选兼容，生成器同时输出（= 第一个 URL）；解析器优先 `urls`，没有时回退 `url`；
- **生产 GitHub catalog 的 `urls`/`url` 必须是绝对 HTTPS URL**；相对 `url` 只允许用于历史 fixture/本地兼容解析，不用于 Release；
- 每个 URL 独立做 §4.3 校验；
- **ID 保留真实包 manifest 大小写**；`a5CLI` 是合法的 catalog ID；Node/Kotlin 的 ID 正则改为大小写混合并做 exact 比较，禁止静默归一化；
- 在线安装要求 `signature` 非空；
- `profile` 必须匹配；`requires.foundation` 必须满足；
- 同一 `id` 一条；版本严格三段数字；
- `sha256` 必须匹配下载内容；
- `expires_at` 默认 **30 天**；过期 catalog 不可用于新的在线安装，本地包不受影响；
- 有效期短于 90 天，便于撤销错误 catalog。

### 4.3 URL 安全策略

- 仅 HTTPS、端口 443、无 userinfo/fragment；
- host 允许列表：
  - `github.com`
  - `objects.githubusercontent.com`
  - `release-assets.githubusercontent.com`
  - `raw.githubusercontent.com`
  - `download.morningcraft.cc`
- 路径禁止 `..`、反斜杠、空段；
- **手动重定向**：Node `redirect:"manual"`；Android `setInstanceFollowRedirects(false)`；每跳重新校验 host/协议/端口/路径；最多 3 跳，第 4 跳拒绝；
- 相对 `Location` 基于当前 URL 解析后再校验；
- 下载失败/内容不匹配时按 `urls[]` 顺序尝试；错误内容绝不接受；
- 单 URL 最长 2048 字符；catalog 最大 256 KiB；包最大 16 MiB；
- 可选 P2：DNS 解析后拒绝私有/回环/链路本地 IP；0.5.0 至少做 host allowlist + 手动重定向。

### 4.4 API 与 contract

| 方法 | 路径 | 语义 |
|---|---|---|
| GET | `/api/cloud/status` | 缓存状态、最后检查、可用包、错误；不联网 |
| POST | `/api/cloud/check` | 拉 primary/fallback catalog，验签，缓存；不下载/安装 |
| POST | `/api/cloud/import` | `{id}`：按 urls 下载、验证、导入本地可用包；不安装到相机 |
| POST | `/api/cloud/clear-cache` | 清理 catalog 缓存；诊断用 |

约束：

- 全部受 loopback session token 保护；
- `check`/`import` 串行，不与 `apply`/`edl` 并发；
- 返回 `source`、`version`、`id`、稳定 `error_code`；
- 失败不改变本地包状态；
- **CON-01**：同步 `workbench/contract.json`、Android `WorkbenchContract.kt`、`web/app.js` 路由/能力表；新增 `cloud`/`download` 能力标记；contract 一致性测试通过。

### 4.5 版本策略

沿用现有 `resolveCloudCatalog`：

| 情况 | 结果 |
|---|---|
| 在线 > 本地/已安装 | 在线可更新 |
| 在线 == 本地/已安装 | 本地 |
| 在线 < 本地/已安装 | 本地，不降级 |
| 在线缺失/无效/过期 | 本地 |
| 无网络 | 本地，不阻塞 |

## 5. 工作分解

### E1 Catalog 协议（P0）

- **CAT-01 默认源**
  - 改 `cloud-catalog.mjs`、`CloudCatalog.kt` 默认 URL 为 Release 资产 + raw fallback；
  - 验收：默认常量无个人站。
- **CAT-02 url/urls/allowlist/ID**
  - 支持 `urls[]` 与可选 `url`；实现 §4.2/4.3；
  - ID 正则放宽为 `^[A-Za-z][A-Za-z0-9-]{0,63}$`，但 resolver/安装账本使用 exact id；
  - 生产 catalog 只允许绝对 URL；相对 URL 仅 fixture/legacy 测试；
  - 验收：`a5CLI` 大小写、绝对 URL、相对 legacy fixture、4 镜像、坏 host、http、userinfo、路径攻击均按预期。
- **CAT-03 过期**
  - `expires_at` 解析/校验；默认 30 天；
  - 验收：过期 fixture 拒绝在线安装，本地可用。
- **CAT-04 签名/配对**
  - 验签先于 JSON 解析；在线包必须有签名；
  - catalog 与 `.sig` 必须来自**同一源、同一对**：Release 的 `catalog.json` + `catalog.json.sig`，或 raw 的 `catalog.json` + `catalog.json.sig`；主源失败时整对切到备用源；
  - 用同一份原始 catalog 字节验签；禁止主源 catalog + 备用源 sig 混用；
  - 固定 `capability-release-public.pem`；
  - 验收：catalog/包改 1 字节均拒绝；混用源必须拒绝。
- **CAT-05 profile/requires/manifest 一致性**
  - 下载后包 manifest 与 catalog `id/version/profile` 一致；
  - 验收：不匹配拒绝。
- **CAT-06 测试**
  - 扩展 Node/Kotlin 测试；共享 fixture 见 TEST-01。

### E2 发布流水线（P0）

- **REL-01 资产命名/清单**
  - 包名 `<id>-<version>-<profile>.tar.gz`；catalog `catalog.json`；签名 `catalog.json.sig`；`SHA256SUMS-0.5.0.txt`；
  - 生成资产清单（name/id/version/sha256/size/signature）。
- **REL-02 生成 catalog（fixture 阶段）**
  - 用本地占位 URL 生成 fixture catalog；**不能作为最终发布物**；
  - 依赖 CAT-01..05。
- **REL-03 最终 catalog**
  - 在 PKG-01/02 锁定包集合后，用真实 Release URL 生成；
  - `--mirror-base` 可选：有 R2 凭据才写入 R2 URL；无凭据只写 Release URL，不写空值/占位值；
  - 签名、验证、SHA；catalog 只含 `photo-enhance`/`devtools-ui`，a5CLI 随包但不进入 catalog。
- **REL-04 Draft Release + 上传**
  - 创建 draft `v0.5.0`；先传包，再传 catalog/sig/SHA；上传后校验资产；
  - 失败可重试；不允许部分上传后直接发布。
- **REL-05 发布 Release**
  - 复核 tag/资产/工作树；发布 draft；不覆盖 0.4.1；
  - 不上传私钥。
- **REL-06 raw fallback**
  - 将同一 catalog/sig 提交到 `main:capability-catalog/v1/`；push；
  - 验证 raw URL 与 Release 资产字节一致、签名一致；
  - 当前 main push 可用；若分支保护/权限导致失败，不阻塞 Release，但必须记录失败、重试，并在 release evidence 标记 `raw_fallback: unavailable`。
- **REL-07 R2 可选镜像**
  - 有凭据时同步 `action_enhance/0.5.0/`；无凭据则记录“未启用”，不阻塞核心发布。
- **REL-08 公网复核**
  - **Release 必须**：下载 catalog、校验签名，并下载 APK/DMG/**四个能力包全部**；缺任一包不通过发布 gate；
  - **raw 尽力而为**：若可用则下载 catalog 校验；不可用则记录 `raw_fallback: unavailable`，不作为发布 gate；
  - 验证通过后记录证据。

### E3 Android（P0）

- **AND-01 网络/缓存**
  - `HttpURLConnection`；连接 5s、读 15s；catalog 256 KiB；包 16 MiB；
  - 磁盘 `filesDir/cloud/`；catalog+sig 原子写；缓存 24h，失败 5min 退避；启动不阻塞。
- **AND-02 catalog 拉取/验签**
  - 主 Release，fallback raw；每源成对下载 `catalog.json` + `catalog.json.sig`；
  - 手动重定向；验签先于解析；不允许跨源配对；
  - 错误分类稳定；混合源 fixture 必须拒绝。
- **AND-03 下载/导入**
  - 按 urls 下载；逐跳校验；SHA/大小/签名；包 manifest 匹配；
  - 调用 `PackageService.importArchive`；不自动 plan/apply。
- **AND-04 路由**
  - `WorkbenchServer.kt` 加 §4.4；loopback token；串行锁；fixture JVM 测试。
- **AND-05 网络安全**
  - 新增 `res/xml/network_security_config.xml`：`cleartextTrafficPermitted=false` 为默认，仅 `127.0.0.1`/`localhost` 允许 cleartext；
  - `AndroidManifest.xml` 引用该配置；WebView loopback 仍可用；
  - 不关闭证书校验；测试外部 HTTP 拒绝、localhost HTTP 可用。
- **AND-06 UI 数据**
  - `/api/cloud/status` 接入 web UI；不新增原生页面。

### E4 macOS（P0）

- **MAC-01 Node 网络/缓存**
  - `local-server.mjs` 加 §4.4；`fetch(...,{redirect:"manual"})`；AbortSignal 超时；原子缓存；
  - catalog/sig 同源成对获取；禁止跨源配对。
- **MAC-02 下载/导入**
  - 同 Android 安全策略；调用 `package_bridge.py import_archive`；不自动 apply。
- **MAC-03 UI 数据**
  - 与 Android 共用 `/api/cloud/*` 响应。
- **MAC-04 打包**
  - 0.5.0 DMG 构建；版本/label；smoke + 包生命周期。
- **MAC-05 公证**
  - 当前无 Developer ID，仅 `WE Development`；
  - 0.5.0 按未公证发布，release notes 写 `notarization=not-performed`；
  - 若用户提供 Developer ID，再补 codesign/notarytool/staple；不作为核心 gate。

### E5 Web UI（P0，最小改动）

- **UI-01 在线状态区**：未检查/检查中/已最新/有更新/不可用；显示 GitHub/R2/本地来源。
- **UI-02 检查更新**：按钮 → `/api/cloud/check`；显示可更新版本；失败提示本地可用。
- **UI-03 下载/导入**：可更新包“下载”；防重复；失败重试/换镜像；导入后刷新本地 available。
- **UI-04 安装确认**：在线/本地同一条现有确认流程；显示来源；不自动安装；不降级。
- **UI-05 文案/错误**：中文为主；不显示 raw JSON/堆栈。

### E6 包与 P1（P0/P1）

- **PKG-01 a5CLI 0.4.1（0.5.0 不发布；版本化布局已预置）**
  - **ID 规则**：包 manifest 保留真实 `a5CLI`；catalog parser 允许大小写混合但 exact 比较；不归一化；
  - **导入边界**：现有 `import_archive` 只接受 optional 包（photo-enhance/devtools-ui），因此 a5CLI 0.4.1 作为 Workbench 随包默认包发布，不出现在在线 catalog；
  - **CLI_LEGACY 精确为 11 项**（不是 9）：`a5CLI`、`c5_camera_control.py`、`c5_diagnostics.py`、`c5_power.py`、`c5_screen_capture`、`c5_status.sh`、`c5_touch.py`、`c5_ui_scene.py`、`bin/a5cli`、`bin/c5`、`c5`；
  - **CLI_041 精确为 12 项**：上述 11 项 + `c5_ui_control.py`；`c5_screen_capture` 路径不变，只重新构建；
  - `layout_for('a5CLI', <0.4.1)` 用 `CLI_LEGACY`；`==0.4.1` 用 `CLI_041`；历史 `>0.4.1` 暂用 legacy，未来新包必须显式加布局；`ALL_LAYOUTS` 同时包含两者；
  - **0.5.0 阻断**：现有 a5CLI 0.4.0 的签名使用 `release-public.pem`，其私钥当前不在本机；没有它不能重新签 `build.json`/默认包，不能把 0.4.1 放入随包默认集；
  - 已预置 `CLI_LEGACY`/`CLI_041` 布局和真实 0.4.0 `load_archive` 验证，但 **0.5.0 继续发布 a5CLI 0.4.0**；a5CLI 0.4.1 留待获得旧 release 私钥后的后续版本。
  - 需要用户支持：找到/恢复旧 `release-public.pem` 对应私钥，或批准一次默认包信任轮换（不在本夜擅自做）。
- **PKG-02 包集合锁定**
  - Foundation 0.4.2、a5CLI 0.4.0、photo-enhance 0.4.4、devtools-ui 0.4.0；
  - 所有包保持原字节/原签名；0.5.0 不重新打包默认包；记录 SHA/签名。
- **PKG-03 版本**
  - Android `versionCode=202612050`、`versionName=0.5.0`；`WorkbenchBuild` = 0.5.0；macOS 同步。
- **PKG-04 Android 全链路**
  - 安装/卸载/更新/回退；四包；前屏 GUI；自动重连；
  - 安装失败、安装中断、旧版本保留；不写 userdata。
- **PKG-05 EDL 只读 smoke**
  - **仅 Android**；macOS 不适用；
  - 只读 GPT/ABL/devinfo；不写入；断言无分区写入、无 userdata 改变；记录日志。
- **PKG-06 口袋 snapshot**
  - 测试期间监控 shutter_key/snapshot；不修改驱动；硬件问题继续独立排查；软件测试不得新增触发。
- **PKG-07 macOS 公证**
  - 见 MAC-05；例外写入 release notes/§9。

### E7 共享测试与文档（P0）

- **TEST-01 共享 fixture**
  - `tests/fixtures/cloud-catalog/`：valid, expired, bad-signature, bad-sha, absolute/relative url, mirrors, old-version, tampered, **a5CLI 大小写**, **CLI_LEGACY 0.4.0**, **CLI_041 0.4.1**;
  - 独立测试密钥/公钥（不是生产密钥）；
  - Node/Kotlin 都读取同一组 fixture。
- **TEST-02 集成 fixture server**
  - 本地 HTTP 服务模拟 200/302/evil redirect/429/500/timeout/tamper/truncated。
- **DOC-01 README/QUICKSTART**
  - 删除个人站默认源；写 GitHub Release + raw fallback、16 MiB 限制、离线回退。
- **DOC-02 Release notes/CHANGELOG**
  - 0.5.0 更新：在线目录、签名、镜像、未公证、a5CLI 继承 0.4.0 的例外。
- **DOC-03 Evidence/评审**
  - 本计划、评审记录、测试矩阵、release evidence。
- **DOC-04 0.4.1 遗留**
  - 见 §9 例外登记。

## 6. 测试计划

### 6.1 单元

- Node/Kotlin：URL/urls、allowlist、过期、签名、版本、profile、requires、重复 ID；
- Python：catalog 生成、包 manifest、签名、CLI 版本化布局；
- Android JVM：route/fixture/error code；CLI old/new load。

### 6.2 集成 fixture

- 200 正常、302 到允许 host、302 到 evil host、相对 Location、跨协议 Location、第 4 跳；
- 超时/断网/429/500；
- 篡改 catalog、篡改包、错误 SHA、错误签名；
- 过期、在线旧/同版本、主源失败/镜像成功/镜像错误；
- 包 manifest id/version/profile 不匹配；
- 缓存只剩 json、只剩 sig、截断、重启后验签。

### 6.3 设备/平台

| 场景 | Android | macOS |
|---|---|---|
| 在线较新/同版本/更旧/缺失 | 必测 | 必测 |
| 断网/主源失败 | 必测 | 必测 |
| 本地 fixture 镜像回退 | 必测 | 必测 |
| 真实 R2 镜像 | 可选 | 可选 |
| 篡改 catalog/包 | 必测 | 必测 |
| 下载→导入→现有安装 | 必测 | 必测 |
| 导入成功但安装失败 | 必测 | 必测 |
| 安装中断/相机重启/旧版本保留 | 必测 | 必测 |
| 安装/卸载/回退全链路 | 必测 | 必测 |
| 不触发 snapshot | 日志核验 | 日志核验 |
| 不写 userdata | 状态核验 | 状态核验 |
| EDL 只读 GPT/ABL/devinfo | 必测（Android 只读） | 不适用（macOS 无 EDL） |

### 6.4 发布后

- Release 公网下载 catalog，验签；raw 若可用则同样校验，不可用则记录；
- Release 下载 APK/DMG/四个能力包全部，SHA 与本地一致；
- 0.4.1 仍可下载/回退；
- 记录 HTTP/DNS/TLS 错误以便区分 GitHub 阻断。

## 7. 发布流程

1. Gate 0：签名身份 smoke、包私钥、CLI 版本化布局、macOS 证书状态；
2. CAT-01..06 完成；
3. Phase 2 fixture catalog；
4. AND/MAC/UI 完成；
5. PKG-01/02 锁定包集合，生成最终 catalog（Release URL）；
6. 全量测试；
7. `v0.5.0` draft release，先包后 catalog，校验资产；
8. 发布；REL-06 raw fallback；REL-07 R2（可选）；REL-08 公网复核；
9. 文档/CHANGELOG/发布说明。

## 8. 回滚

- 在线失败不改变本地包；
- catalog 错误：重新签名并替换 Release 资产，缩短缓存；不删除旧 Release；
- 客户端可退回 0.4.1；包回退走现有流程；
- 不自动降级。

## 9. 0.4.1 遗留项：关闭或明确例外

| 项 | 处理 | 状态口径 |
|---|---|---|
| Android 安装/卸载/回退回归 | PKG-04 | 必须关闭 |
| a5CLI 0.4.1 | PKG-01；旧 release 私钥缺失，无法重签 build.json/默认包 | **明确例外**：0.5.0 继续 a5CLI 0.4.0；versioned layout 已预置，待旧私钥恢复/信任轮换后发布；release notes 记录 |
| 目录包集合 | PKG-02；已有三包保持原字节，只加 a5CLI | 关闭 |
| macOS 公证 | 无 Developer ID；MAC-05 | **明确例外**：`notarization=not-performed`，release notes 记录，不算已公证 |
| ui-render 禁用 | 非目标 | **明确排除**：不打包、不启用 |
| 口袋 snapshot | PKG-06 监控；硬件/机械问题 | **外部问题**：软件不新增触发；owner=用户/售后；证据=调查笔记；release notes 记录，不声称修复 |
| EDL 写入 | 非目标；只读 smoke | **明确排除**：不改写入策略；只读通过；owner=设备验收；证据=日志 |

> 例外登记必须包含 owner、理由、证据、release notes 位置；没有登记的例外不算关闭。
>
> 当前例外登记：macOS 公证（owner=发布；理由=无 Developer ID；证据=钥匙串检查；release notes=0.5.0）；ui-render（owner=产品；理由=屏幕冻结未闭环；release notes=已知边界）；口袋 snapshot（owner=用户/售后；理由=硬件/机械；证据=`action5/notes/action5_2026_12_03_口袋snapshot_shutter_key调查.md`）；EDL 写入（owner=设备验收；理由=风险/范围；release notes=安装提示）。

## 10. 风险与已确认决策

| 风险 | 缓解 |
|---|---|
| GitHub 中国大陆不稳定 | Release + raw + 可选 R2；超时/回退；错误诊断 |
| GitHub API 限流 | 不用 API，静态 catalog |
| 账号被入侵 | catalog/包强签名；SHA；固定公钥 |
| SSRF | host allowlist、手动重定向、HTTPS；P2 DNS 私网拒绝 |
| Android 明文 | 仅 localhost 明文，外部 HTTPS |
| 包私钥 | 已 smoke；Gate 0 再验；不可用则 a5CLI 例外 |
| 无 Developer ID | 未公证发布，文档明确 |
| catalog 错误传播 | 30 天有效期 + 24h 缓存 + 紧急 re-sign/clear-cache |
| 包大小 | 统一 16 MiB，不提高导入上限 |
| Pages 未启用 | 不用 Pages；Release 资产默认 |

### 已确认决策

1. R2 仅可选镜像，不作为 0.5.0 发布 gate；生产 catalog 只在有凭据时写 R2 URL。
2. 无 Developer ID，0.5.0 未公证发布；release notes 写 `notarization=not-performed`。
3. a5CLI 0.4.1 **不随 0.5.0 发布**：旧 release 私钥不在本机，无法重签默认包；0.5.0 继续 a5CLI 0.4.0，版本化布局已预置，留待后续。
4. Foundation/photo-enhance/devtools-ui 保持原字节/原签名，只新增 a5CLI。
5. catalog 有效期 30 天。

## 11. 执行顺序与依赖

```text
Gate 0  评审 + 决策确认
Phase 1 CAT-01..06 + TEST-01/02
Phase 2 REL-01/02（fixture only）
Phase 3 CON-01 + AND-01..06 + MAC-01..04 + UI-01..05
Phase 4 PKG-01..07 + TEST/设备验收
Phase 5 REL-03..08 + 发布
```

- Phase 2 不能生成最终 catalog；
- 最终 catalog 必须在 PKG-01/02 后生成；
- 设备测试必须等客户端/包稳定；
- 发布前必须过 §6 矩阵和 Gate 0。

## 12. Definition of Done

- [ ] §9 全部关闭或有登记的、用户接受的例外；
- [ ] 默认运行时代码无个人站 URL；
- [ ] Release catalog 可拉取、验签、缓存、过期处理；raw 可用或已记录 `raw_fallback: unavailable`；
- [ ] Android/macOS 在线检查/下载/导入/安装全链路通过；
- [ ] 断网/主源失败/镜像/篡改/降级/安装失败全部按预期；
- [ ] 0.5.0 APK/DMG/四包/catalog 发布并公网校验；
- [ ] README/CHANGELOG/发布说明/测试证据完成；
- [ ] 没有新增 snapshot 触发或 userdata 写入；
- [ ] 外部评审问题全部关闭。

## 13. 执行记录

### 2026-12-05 Phase 1（进行中）

- [x] `cloud-catalog.mjs`：GitHub Release 主源 + raw 备用源常量；
- [x] Node/Kotlin：`urls[]` + 可选 `url`、host allowlist、absolute-HTTP 规则、mixed-case exact ID、`expires_at`；
- [x] `tools/build-cloud-catalog.py`：GitHub/Release/mirror URL、`expires-days`、真实签名验证；
- [x] Node catalog tests 10/10；Android CloudCatalog tests 10/10；
- [x] 真实 a5CLI 0.4.0 `load_archive` 11 项通过；
- [ ] CAT-06 共享 fixture / TEST-01/02（尚未开始）；
- [ ] 客户端/API/UI、Release、PKG-01..07 尚未开始。

Phase 1 只改了解析器/生成器，没有接相机、没有发布、没有改包布局。


### 2026-12-07 Phase 1/2/3 macOS 基础

- [x] Node `cloud-source.mjs`：主/备源成对拉取、签名先于解析、手动重定向/allowlist、缓存、过期、镜像、下载/导入回调；7/7 tests；
- [x] Node local server 增加 `/api/cloud/status|check|import|clear-cache`；
- [x] 共享前端增加最小在线能力包面板；macOS `cloud` capability 开启；
- [x] contract 增加 `cloud` 能力/4 条 route；Android 先保留 `cloud:false`，等原生实现再接；
- [x] `CLI_LEGACY` 11 项 / `CLI_041` 12 项版本化布局；真实 a5CLI 0.4.0 `load_archive` 11 项通过；
- [x] catalog builder 默认只收 optional 包（含 `--include-default` 仅 fixture）；
- [ ] Android `CloudSource`/路由/UI、双 key 信任、最终 catalog、设备验收尚未完成。

### 2026-12-07 Android 在线目录 / 构建

- [x] `CloudSource.kt`：Android 原生 catalog/signature/expiry/cache/手动重定向/多镜像/SHA/导入；
- [x] `WorkbenchServer` 四条 cloud 路由 + Android contract/capability；
- [x] 网络配置：默认禁明文，仅 127.0.0.1/localhost 放行；
- [x] Android `CloudSourceTest` 4/4；全套 JVM 239 项通过（0 failures/errors）；
- [x] APK 0.5.0 构建并安装 Xiaomi 14；`/api/capabilities` 显示 `cloud:true`，`/api/cloud/status` 正常返回空缓存；
- [x] macOS 0.5.0 DMG 构建，smoke PASS；APK `ad4f8e40…`，DMG `2b41d78c…`；
- [x] optional-only signed catalog + release asset set `dist/cloud-0.5.0/`；2 个 optional 包，catalog 验签通过；
- [ ] 真机相机包安装/回退、EDL 只读验收按用户安排后做；
- [ ] a5CLI 0.4.1 因旧 release 私钥缺失，0.5.0 明确不发布。
