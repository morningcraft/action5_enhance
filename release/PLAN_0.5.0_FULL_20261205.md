# Action 5 Workbench 0.5.0 完整实施计划

状态：**Draft for external review**  
分支：`feat/cloud-catalog-github-20261205`  
基线：`main` / Workbench 0.4.1  
目标版本：**0.5.0**（不是 0.5.1；0.5.1 只用于 0.5.0 发布后修复）  
日期：2026-12-05

> 本文是 0.5.0 的唯一执行计划。外部评审通过前不开始功能实现。  
> 本文替代 `PLAN_0.5.0_GITHUB_CATALOG_20261205.md` 的简版范围；后者保留为初始记录。

---

## 1. 目标

0.5.0 只做一件事：**让能力包的版本检查与安装在 GitHub 上闭环，不依赖个人站，同时把 0.4.1 遗留的发布质量问题一起收口。**

用户结果：

- 打开工作台可以检查在线能力包版本；
- 有更新时显示版本、来源和说明，由用户确认后下载；
- 下载包经过 SHA-256 + Ed25519 包签名验证，再走现有安装/卸载/回退流程；
- GitHub 不可达、限流、断网时自动使用本地随包能力；
- 没有任何个人站 URL 是默认依赖；
- Android 和 macOS 行为一致；
- 0.5.0 的 APK/DMG/能力包/目录均可复现、可校验、可回滚。

### 成功标准

1. `grep -R "packages.morningcraft.cc"` 在运行时代码/默认配置中为 0 命中。
2. 默认 catalog 来自 GitHub；客户端不调用 `api.github.com` 做每次检查。
3. 签名错误、SHA 错误、过期 catalog、降级版本、非允许 host 全部拒绝。
4. 同一功能在 Android 与 macOS 上通过同一组 fixture 测试。
5. GitHub 断网时启动、状态读取、本地安装均不受影响。
6. GitHub 不可达但 R2 可用时，下载成功（如果 R2 镜像启用）。
7. 0.5.0 发布后从公网重新下载所有产物，SHA-256 与本地一致。
8. 0.4.1 遗留 P1（见 §9）全部关闭，或有明确的、经用户接受的例外记录。

## 2. 非目标（0.5.0 不做）

- 新相机功能、新 LUT 算法、新拍照/视频能力；
- 工作台 UI 大改版/视觉重做；
- 账号、登录、云端用户体系；
- 个人站/个人域名作为默认依赖；
- Windows 客户端；
- `ui-render` 离屏 GUI 捕获（继续保持禁用，不进入稳定功能）；
- 修改 EDL 写入算法或 userdata 策略；
- 0.5.1。

## 3. 当前基线

### 3.1 已发布

- Workbench 0.4.1，GitHub `v0.4.1`，APK/DMG 已发布并校验；
- 能力包：Foundation 0.4.2、a5CLI 0.4.0、photo-enhance 0.4.4、devtools-ui 0.4.0；
- 前屏 GUI 健康恢复已进入 0.4.1 camera lifecycle；
- Android 卸载/重装 devtools-ui 已通过；回退在修复前通过，修复未改回退算法。

### 3.2 0.5 分支已有代码

分支已导入（commit `0ac4907`）：

- `workbench/cloud-catalog.mjs`：catalog 解析、签名验证、版本选择；
- `workbench/cloud-catalog.test.mjs`；
- `workbench/android/.../CloudCatalog.kt` + `CloudCatalogTest.kt`；
- `tools/build-cloud-catalog.py`。

这些只是**纯解析/策略层**，没有网络 I/O、没有 UI、没有安装接线。

### 3.3 当前阻断/缺口

- `CLOUD_CATALOG_URL` / `DEFAULT_URL` 仍指向 `packages.morningcraft.cc`；
- 解析器拒绝绝对 URL（`url must be a relative path`），GitHub Release 资产不可用；
- catalog 无 `expires_at`，无多镜像 `urls[]`；
- 客户端无 catalog 缓存、网络层、下载器、在线更新 UI；
- Android manifest 的 `usesCleartextTraffic="true"` 需要收紧（保留 127.0.0.1 回环 HTTP）；
- 没有 GitHub Release 生成/签名/上传流水线；
- 没有 a5CLI 0.4.1 包；
- 0.4.1 发布后尚未重跑 Android 回退全链路；
- macOS Developer ID/公证未完成；
- 口袋 snapshot 已确认由快门键 GPIO/IRQ 230 触发，属于硬件/机械排查项，不是 0.5.0 软件修复项。

### 3.4 签名材料

- 项目能力包/catalog 身份：`~/.config/action5-enhance/signing/release-ed25519-v1`；
- 公钥：`workbench/capability-release-public.pem`（SPKI SHA-256 `a3c603a148bff6a7ff0c545267217b1be94af21b814a145b557b65e02219e14d`）；
- 私钥只在本机 0600，不进入 Git/CI；
- `workbench/release-public.pem` 是另一把 release 身份（`75ab52...`），**不用于 catalog/能力包签名**，不得混用；
- 构建前必须跑 `python3 tools/signing_identity.py inspect` 确认身份和私钥可用。

## 4. 范围与组件

```text
GitHub Pages / raw / Release Assets
        │ signed catalog.json + catalog.json.sig
        ▼
Workbench native server (Android / macOS)
        ├─ fetch + verify catalog
        ├─ cache verified bytes
        ├─ resolve versions (never downgrade)
        ├─ download selected package from GitHub/R2
        ├─ verify SHA-256 + package Ed25519 signature
        └─ import into existing PackageService (no auto install)
        ▼
Shared web UI (minimal online source states)
        ▼
Existing plan/apply install lifecycle
```

### 4.1 GitHub 源

默认（建议）：

```text
Catalog Pages:
https://morningcraft.github.io/action5_enhance/capability-catalog/v1/catalog.json

Catalog raw fallback:
https://raw.githubusercontent.com/morningcraft/action5_enhance/main/capability-catalog/v1/catalog.json

Package:
https://github.com/morningcraft/action5_enhance/releases/download/v0.5.0/<asset>

Mirror:
https://download.morningcraft.cc/action_enhance/0.5.0/<asset>
```

- Pages 为主源；raw 为 catalog 备用源；Release 资产为包主源；
- R2 为可选镜像，catalog `urls[]` 第二个地址；
- **不使用 `api.github.com` 做版本检查**；
- catalog 同时作为 Release 附件保存一份，便于审计。

### 4.2 Catalog schema（schema 1 的兼容扩展）

```json
{
  "schema": 1,
  "profile": "ac204-b4deabe-5.15.123-ab602",
  "generated_at": "2026-12-05T00:00:00Z",
  "expires_at": "2026-03-05T00:00:00Z",
  "packages": [
    {
      "id": "photo-enhance",
      "version": "0.4.4",
      "requires": { "foundation": ">=0.4.1,<0.6.0" },
      "sha256": "<64 hex>",
      "signature": "<base64 Ed25519>",
      "size": 123456,
      "urls": [
        "https://github.com/morningcraft/action5_enhance/releases/download/v0.5.0/<asset>",
        "https://download.morningcraft.cc/action_enhance/0.5.0/<asset>"
      ],
      "notes": "optional"
    }
  ]
}
```

规则：

- `schema` 仍为 1；新增 `expires_at`、`packages[].urls` 是可选字段，旧客户端可忽略；新客户端优先 `urls`，向后兼容 `url`；
- 在线安装要求 `signature` 非空；不允许从 catalog 安装无签名包；
- `profile` 必须匹配当前相机；`requires.foundation` 必须满足；
- 同一 `id` 只能出现一次；
- `version` 严格三段数字；
- `sha256` 必须匹配下载内容；
- `generated_at`/`expires_at` 使用 UTC ISO-8601；
- 过期 catalog 不能用于新的在线安装，但本地包不受影响。

### 4.3 URL 安全策略

catalog 中的绝对 URL 必须满足：

- 仅 `https://`；
- 无 userinfo、无 fragment、端口 443；
- host 在允许列表：
  - `github.com`
  - `objects.githubusercontent.com`
  - `release-assets.githubusercontent.com`
  - `morningcraft.github.io`
  - `raw.githubusercontent.com`
  - `download.morningcraft.cc`
- 路径不允许 `..`、反斜杠、空段；
- 每次重定向都重新校验 host，最多 3 跳；
- 下载失败/内容不匹配时，按 `urls[]` 顺序尝试下一个；
- 不把 catalog 的 URL 直接渲染为可点击链接，必须经 native 下载器。

### 4.4 客户端 API

共享 web UI 只调用本机 loopback API；native 端负责网络与验证。

| 方法 | 路径 | 语义 |
|---|---|---|
| GET | `/api/cloud/status` | 返回缓存状态、最后检查时间、可用包、错误；不联网 |
| POST | `/api/cloud/check` | 拉取 primary/fallback catalog，验签，缓存；返回可更新列表；不下载包、不安装 |
| POST | `/api/cloud/import` | 请求 `{id}`，从 catalog 的 `urls[]` 下载、验 SHA/签名、调用现有 `PackageService.importArchive`；**只导入本地可用包，不安装到相机** |
| POST | `/api/cloud/clear-cache` | 清内存/磁盘 catalog 缓存（可选，用于诊断） |

约束：

- 所有路由都受现有 loopback session token 保护；
- `check`/`import` 串行，不能与 `apply`/`edl` 并发；
- `import` 最大包大小 64 MiB；下载超时 60s；总尝试时间 120s；
- 返回结构包含 `source`（github/r2/local）、`version`、`id`、`error_code`；
- 失败不改变本地包状态。

### 4.5 版本选择策略

沿用现有 `resolveCloudCatalog`：

| 情况 | 结果 |
|---|---|
| 在线版本 > 本地/已安装 | 在线可更新 |
| 在线版本 == 本地/已安装 | 本地，不提示更新 |
| 在线版本 < 本地/已安装 | 本地，不降级 |
| 在线缺失 | 本地 |
| catalog 无效/签名失败/过期 | 本地，记录错误 |
| 无网络 | 本地，不阻塞 |

## 5. 工作分解

任务字段：ID / 改动 / 依赖 / 验收。执行时每项必须留测试或证据。

### E1 Catalog 协议与安全（P0）

- **CAT-01 默认源切换**
  - 改 `workbench/cloud-catalog.mjs` 的 `CLOUD_CATALOG_URL`、`CloudCatalog.DEFAULT_URL`；
  - 改为 Pages 主源；新增 raw fallback 常量；
  - 验收：默认常量不含个人站；grep 验证。
- **CAT-02 绝对 URL + 多镜像**
  - `parseCloudCatalog` 支持 `url` 相对路径和 `urls[]` 绝对 HTTPS；
  - 增加 host allowlist、userinfo/fragment/端口/路径校验；
  - catalog schema 校验；旧相对 URL 仍兼容；
  - 验收：允许 GitHub/R2；拒绝 `evil.com`、`http://`、`../`、userinfo、非 443。
- **CAT-03 过期与缓存语义**
  - 新增 `expires_at`；`parseCloudCatalog` 返回/校验；
  - 过期 catalog 不得驱动在线安装；本地包继续可用；
  - 验收：过期 fixture 拒绝，错误码稳定。
- **CAT-04 签名链**
  - catalog 签名验证必须先于 JSON 解析；
  - 在线包必须带 base64 签名；包导入后再次验证；
  - 固定 `capability-release-public.pem`；禁止动态公钥；
  - 验收：改 1 字节 catalog/包均拒绝。
- **CAT-05 版本/依赖/profile**
  - 保留现有策略；新增 `requires.foundation` 校验；
  - 在线包安装前检查 catalog `id/version/profile` 与包 manifest 一致；
  - 验收：错误 profile/版本不匹配拒绝。
- **CAT-06 测试**
  - 扩展 `cloud-catalog.test.mjs`、`CloudCatalogTest.kt`；
  - 覆盖：绝对 URL、镜像、过期、签名、降级、profile、重复 ID；
  - `node --test workbench/cloud-catalog.test.mjs`、Android JVM tests 通过。

### E2 GitHub 发布流水线（P0）

- **REL-01 Catalog 生成器**
  - 扩展 `tools/build-cloud-catalog.py`：
    - `--github-repo morningcraft/action5_enhance`
    - `--release-tag v0.5.0`
    - `--mirror-base https://download.morningcraft.cc/action_enhance/0.5.0`
    - `--expires-days 90`
  - 生成 `urls[]`；保留 `url` 兼容；
  - 签名 + 验证；输出 SHA。
- **REL-02 包清单与版本**
  - 确定 0.5.0 包集合：
    - Foundation 0.4.2（不变）
    - a5CLI 0.4.1（见 PKG-01）
    - photo-enhance 0.4.4（不变）
    - devtools-ui 0.4.0（不变）
  - 生成 `build.json`/`optional/`；校验每个包 manifest 与签名。
- **REL-03 GitHub Release**
  - 打包 APK/DMG/能力包/catalog/catalog.sig/SHA256SUMS；
  - 用 `gh release create v0.5.0` 上传；tag 指向 0.5.0 提交；
  - 不上传私钥、不把签名私钥放入 Actions。
- **REL-04 R2 镜像**
  - 同步 APK/DMG/包/catalog 到 `action_enhance/0.5.0/`；
  - 记录 SHA；不覆盖 0.4.1 对象。
- **REL-05 发布后校验**
  - 从 GitHub 和 R2 各下载一次 APK/DMG/至少一个包；
  - SHA-256 与本地一致；catalog 验签通过；
  - 写入 release evidence。

### E3 Android 客户端（P0）

- **AND-01 网络/缓存基础设施**
  - 使用 `HttpURLConnection`（不引入新依赖）；
  - 超时：连接 5s、读取 15s；catalog 最大 256 KiB；包最大 64 MiB；
  - 磁盘缓存：`filesDir/cloud/catalog.json` + `.sig`；原子写；
  - 缓存成功 24h；失败 5min 退避；启动不阻塞。
- **AND-02 Catalog 拉取/验签**
  - 主源 Pages，失败 fallback raw；
  - 验签在解析前；只缓存已验证 bytes；
  - 网络错误、HTTP 非 200、内容过大、重定向非法均归类为 `cloud_unavailable`。
- **AND-03 下载/导入**
  - 按 `urls[]` 顺序下载；每次重定向校验 host；
  - 校验 SHA-256、大小、catalog 签名 base64；
  - 匹配 package manifest `id/version/profile`；
  - 调用现有 `PackageService.importArchive(archive, signatureBase64)`；
  - 不自动 `plan/apply`。
- **AND-04 路由**
  - 在 `WorkbenchServer.kt` 加 §4.4 路由；
  - 复用 loopback token、`withAdbOperation` 串行锁；
  - 错误映射为稳定 `code`；
  - 新增 JVM 测试（fixture HTTP server）。
- **AND-05 网络安全配置**
  - 保留 127.0.0.1 明文（WebView loopback 必需）；
  - 外部只允许 HTTPS；若使用 `network_security_config.xml`，确保 localhost 例外；
  - 不全局关闭证书校验。
- **AND-06 Android UI 数据**
  - `/api/cloud/status` 数据接入 web UI；
  - 不新增 Android 原生页面。

### E4 macOS 客户端（P0）

- **MAC-01 Node 网络层**
  - `workbench/local-server.mjs` 增加 §4.4 路由；
  - Node `fetch`（或现有 runtime）带 AbortSignal 超时；
  - 缓存目录使用 app data 下 `cloud/`；原子写；
  - 不支持明文 HTTP（除 loopback）。
- **MAC-02 下载/导入**
  - 同 Android 的 URL 顺序、host 校验、SHA/签名/包 manifest 校验；
  - 调用现有 `package_bridge.py import_archive` 流程；
  - 不自动 apply。
- **MAC-03 macOS UI 数据**
  - 与 Android 共用 `/api/cloud/*` 响应；
  - 共享 web UI 无需平台分叉。
- **MAC-04 macOS 打包**
  - 0.5.0 DMG 构建；版本/label 更新；
  - Developer ID/公证见 MAC-05；
  - DMG smoke + 包生命周期。

### E5 共享 Web UI（P0，最小改动）

- **UI-01 在线状态区**
  - 扩展包页增加“在线目录”状态：未检查/检查中/已最新/有更新/不可用；
  - 显示来源：GitHub / R2 / 本地；
  - 不改变现有布局体系，不新增页面。
- **UI-02 检查更新**
  - 按钮触发 `/api/cloud/check`；
  - 展示可更新包与版本；
  - 失败显示可读错误和“使用本地包”提示。
- **UI-03 下载/导入**
  - 对可更新包提供“下载”按钮；
  - 下载中禁用重复点击；失败可重试/换镜像；
  - 导入成功后刷新本地 available 列表，再走现有选择/安装确认。
- **UI-04 交互安全**
  - 不发生自动下载/自动安装；
  - 在线包和本地包在同一条安装确认流程里显示来源；
  - 版本降级不显示“更新”。
- **UI-05 可访问性/文案**
  - 中英文案一致（项目当前中文 UI 为主）；
  - 错误不显示 raw JSON/堆栈。

### E6 能力包与 P1 收口（P0/P1）

- **PKG-01 a5CLI 0.4.1**
  - 纳入 `c5_ui_control.py`、`c5_screen_capture --plane` 等已评审改动；
  - **排除** `ui-render` 不安全离屏捕获；
  - 更新包 manifest/版本/布局；
  - 签名并加入 catalog；
  - 验收：导入、安装、CLI 基本命令；不触发 snapshot。
- **PKG-02 包集合锁定**
  - 0.5.0 catalog 只包含上述 4 个包；不临时加新功能包；
  - 每个包记录 id/version/sha256/signature；
  - 确认 package signing private key 与 capability public key 匹配。
- **PKG-03 版本号**
  - Workbench Android `versionCode=202612050`、`versionName=0.5.0`；
  - `WorkbenchBuild.VERSION/LABEL` = 0.5.0；
  - macOS label/version 同步；
  - 不改能力包版本除 a5CLI。
- **PKG-04 Android 全链路回归**
  - 安装/卸载/更新/回退；
  - 四包状态、前屏 GUI 健康、自动重连；
  - 不重复点击、不写 userdata；
  - 记录设备/固件/时间/文件。
- **PKG-05 EDL 只读 smoke**
  - 只读 GPT/ABL/devinfo 或现有只读路径；
  - **不做写入**（写入需单独授权）；
  - 确认 0.5.0 没回归 9008/EDL 只读。
- **PKG-06 口袋 snapshot 复核**
  - 0.5.0 测试期间监控 `shutter_key`/snapshot 事件；
  - 不修改 key 驱动；已有硬件报告继续独立排查；
  - 验收：软件测试未新增 snapshot 触发；若硬件复现，记录为外部问题。
- **PKG-07 macOS 公证**
  - 检查 `security find-identity -v -p codesigning`；
  - 有 Developer ID：codesign + notarytool + staple；
  - 无：0.5.0 以现有签名方式发布，release notes 明确 `notarization=not-performed`，不伪装成已公证；
  - 这是发布质量项，不阻塞核心在线目录功能。

### E7 文档与发布（P0）

- **DOC-01 README/QUICKSTART**
  - 删除个人站默认源；写 GitHub 源、支持范围、离线回退；
  - 说明 0.5.0 不是新相机功能版本。
- **DOC-02 发布说明/CHANGELOG**
  - 0.5.0 更新日志：GitHub 在线目录、签名、镜像、a5CLI 0.4.1、回归/公证状态；
  - 不写未验证功能。
- **DOC-03 计划/证据**
  - 本文、评审记录、测试矩阵、release evidence 归档。
- **DOC-04 0.4.1 遗留清单**
  - 关闭/记录：snapshot 硬件、ui-render、a5CLI、公证、回退回归。

## 6. 测试计划

### 6.1 单元

- Node：catalog URL/allowlist、过期、签名、版本、镜像顺序；
- Kotlin：同一组 fixture，确保跨平台一致；
- Python：catalog 生成器、包 manifest、签名；
- Android JVM：router/fixture、错误码。

### 6.2 集成（本地 fixture server）

模拟：

- 正常 catalog（Pages 风格）；
- 302 到 GitHub 资产 host；
- 302 到非允许 host（拒绝）；
- 超时/断开；
- 429/500；
- 篡改 catalog 1 字节；
- 篡改包 1 字节；
- 错误 SHA；
- 过期 catalog；
- 在线旧版本；
- 在线同版本；
- 主源失败、镜像成功；
- 主源内容错误、镜像正确（必须拒绝错误内容后尝试下一个）；
- 包 manifest id/version/profile 不匹配。

### 6.3 设备/平台

| 场景 | Android | macOS |
|---|---|---|
| 在线较新 | 必测 | 必测 |
| 在线同版本 | 必测 | 必测 |
| 在线缺失/过期 | 必测 | 必测 |
| 断网 | 必测 | 必测 |
| 主源失败/镜像成功 | 必测 | 必测 |
| 篡改包 | 必测 | 必测 |
| 下载后导入 + 现有安装 | 必测 | 必测 |
| 安装/卸载/回退回归 | 必测（相机） | 必测（相机） |
| 不触发 snapshot | 日志核验 | 不适用/日志核验 |

### 6.4 发布后验证

- GitHub 公网下载 APK/DMG/至少一个包；
- R2 镜像下载同一对象；
- SHA-256 与本地/发布清单一致；
- catalog 签名验证通过；
- 0.4.1 仍可下载/回退。

## 7. 发布流程

1. 确认签名身份（`tools/signing_identity.py inspect`）；
2. 构建 Workbench 0.5.0 APK/DMG；
3. 构建 a5CLI 0.4.1 包；确认其余包不变；
4. 生成 catalog（GitHub URL + R2 URL），签名并验证；
5. 本地全量测试；
6. 创建 GitHub Release `v0.5.0`，上传：
   - APK
   - DMG
   - 四个能力包 + `.sig`
   - `catalog.json` + `catalog.json.sig`
   - `SHA256SUMS-0.5.0.txt`
7. 同步 R2 `action_enhance/0.5.0/`；
8. 公网下载校验；
9. 更新 README/CHANGELOG/发布说明；
10. 发布后观察 GitHub/R2 下载与错误日志。

## 8. 回滚

- 客户端：在线失败不改变本地包；0.5.0 保留 0.4.1 下载；
- 发布：如 catalog 错误，替换 catalog + 重新签名；不删除旧 Release；
- 代码：分支保留；不 force-push main/tag；
- 相机：沿用现有包回退流程；不自动降级。

## 9. 0.4.1 遗留项（全部纳入 0.5.0 收口）

| 项 | 处理 | 验收 |
|---|---|---|
| Android 安装/卸载/回退回归 | PKG-04 | 相机全链路通过 |
| a5CLI 0.4.1 未打包 | PKG-01 | 包签名/导入/命令通过 |
| 目录只含旧签名包还是重打包 | PKG-02/REL-02 | 包集合固定并记录 |
| macOS 公证未做 | PKG-07 | 有证书则公证；无则明确例外 |
| ui-render 禁用 | 非目标 | 0.5.0 不打包/不启用 |
| 口袋 snapshot | PKG-06 | 记录为硬件问题；测试不新增触发 |
| EDL 写入未重验 | 非目标（只读 smoke） | 不改变写入策略；只读通过 |

## 10. 风险与待决策

| 风险/决策 | 影响 | 建议 |
|---|---|---|
| GitHub 在中国大陆不稳定 | 在线检查/下载失败 | Pages/raw + R2 镜像；超时/回退 |
| GitHub API 限流 | 检查失败 | 不用 API，静态 catalog |
| GitHub 账号被入侵 | 恶意包 | 强制 Ed25519 catalog/包签名、SHA |
| 绝对 URL 引入 SSRF | 本机网络被滥用 | host allowlist、重定向逐跳校验、仅 HTTPS |
| Android 明文配置 | 外部 HTTP 风险 | 仅 localhost 明文，外部 HTTPS |
| 包签名私钥不可用 | a5CLI 无法打包 | Gate 0 检查；不可用则 a5CLI 不升级并记录 |
| macOS 无 Developer ID | 无法公证 | 评审时确认；无证书则显式例外 |
| catalog 过期导致无法更新 | 用户困惑 | 90 天有效期，UI 明确提示“使用本地包” |
| GitHub Pages 配置 | URL 不可用 | 同时保留 raw fallback；Release 附件审计 |

### 待评审确认

1. 主 catalog 是否用 GitHub Pages（建议是）还是只使用 Release 资产 `releases/latest/download/catalog.json`？
2. R2 镜像是否作为 0.5.0 必选验收（建议是，至少一个包）？
3. a5CLI 0.4.1 是否进入 0.5.0 catalog（建议是；它是已有诊断工具，不是新相机功能）？
4. macOS 公证是否有可用 Developer ID（没有则按 PKG-07 例外）？
5. catalog 有效期 90 天是否合适？

## 11. 执行顺序

```text
Gate 0  外部评审 + 修订（本文件）
Phase 1 CAT-01..06 + 单测
Phase 2 REL-01..05（可用 fixture catalog）
Phase 3 AND-01..06 + MAC-01..04 + UI-01..05
Phase 4 PKG-01..07 + REG/设备验收
Phase 5 发布 0.5.0
```

依赖：

- CAT 完成前不做客户端网络；
- fixture catalog 完成前不做 GitHub Release；
- 包集合锁定后才生成最终 catalog；
- 设备测试必须等客户端/包都稳定；
- 发布前必须过测试矩阵和评审 gate。

## 12. Definition of Done

- [ ] §9 全部关闭或有用户接受的例外；
- [ ] 默认运行时代码无个人站 URL；
- [ ] GitHub catalog 可拉取、验签、缓存、过期处理；
- [ ] Android/macOS 在线检查/下载/导入/现有安装全链路通过；
- [ ] 断网/主源失败/镜像/篡改/降级全部按预期；
- [ ] 0.5.0 APK/DMG/四包/catalog 发布并公网校验；
- [ ] README/CHANGELOG/发布说明/测试证据完成；
- [ ] 没有新增 snapshot 触发或 userdata 写入；
- [ ] 外部评审问题全部关闭。
