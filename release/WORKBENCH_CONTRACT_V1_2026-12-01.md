# Workbench 共享 API 合约 v1 与前端平台无关化（CP0）

日期：2026-12-01  
状态：已实现，离线与浏览器回归通过；真机 Android 后端由 CP2 并行实现  
适用范围：`action5_enhance/workbench`、后续 macOS App 壳、Android App  
关联：[跨平台实施计划](WORKBENCH_CROSS_PLATFORM_IMPLEMENTATION_PLAN_2026-12-01.md) · [跨平台架构](WORKBENCH_CROSS_PLATFORM_ARCHITECTURE_2026-12-01.md)

## 1. 合约文件

新增两个共享文件，作为 macOS Node 后端、Android Kotlin 后端和浏览器测试的唯一事实源：

- [`workbench/contract.json`](../workbench/contract.json)：`contract_version: 1`，15 个 capability、23 条路由、错误码。
- [`workbench/contract.mjs`](../workbench/contract.mjs)：Node 侧读取、平台默认能力、路由匹配、能力缺口检查、capabilities 响应构造。

`contract.json` 是 JSON，Android 侧可直接复制进 assets 或构建期读取，不需要解析 JS。

## 2. 平台能力

同一套前端，平台差异只通过 `GET /api/capabilities` 返回的 capability 出现：

| capability | macOS | Android（CP2 基线） | 说明 |
|---|---|---|---|
| `flash` | true | false | 刷机/解锁页面是否作为主动作 |
| `edl` | true | false | macOS 的完整 9008/EDL 准备流程 |
| `edlRead` | false | true（CP3 起） | Android 独立的 9008 只读备份（GPT/ABL/devinfo），不写分区 |
| `edlWrite` | false | true（CP4 起） | Android 独立的 9008 写入解锁（D1 devinfo + 候选 ABL 两槽）；macOS 用既有 `edl` 流程 |
| `adb` | true | true（CP5A 运行时） | Root ADB / 验证相关 |
| `packageImport` | true | false | 导入能力包 |
| `packageInstall` | true | false | 安装/卸载/回退、扩展包页 |
| `nativeExtension` | true | false | native 能力包 |
| `shutdown` | true | true | 退出工作台 |
| `fileImport` | true | true | `<input type=file>` 可用 |
| `diagnosticsExport` | true | true | 诊断导出 |
| `download` | true | false | 浏览器下载回退到后端保存 |
| `clipboard` | true | false | 剪贴板 API，失败时用 textarea 回退 |
| `screenAlwaysOn` | false | true | Android 保持屏幕常亮 |
| `usbPermissionPrompt` | false | true | Android USB 权限弹窗提示 |

Android CP2 只开放设备连接状态；CP3 起新增 `edlRead` 只读备份，`edl`（写入/刷机）仍为 false。CP4/CP5 落地后只改 capability，不改前端业务分支。Android 表在 `contract.json` 的 `platforms.android`，后续调整必须同步 updated 文档和测试。

## 3. API 路由

路由表在 `contract.json.routes`，每条含 `method`、`path`、`mutating`、`requires`：

- `GET /api/capabilities`（本版新增）
- `GET /api/state`
- `GET /api/prepare`、`GET /api/prepare/usb-state`
- `POST /api/prepare/{identify,unlock,verify-boot,repair,restore,reset,route}`（requires `edl`）
- `POST /api/edl/read`（requires `edlRead`；CP3 Android 只读备份，成功返回 GPT/ABL/devinfo 路径与 SHA-256）
- `POST /api/edl/write`（requires `edlWrite`；CP4 Android 写入解锁，成功返回备份/写入/回读/回滚信息）
- `POST /api/adb/verify`（requires `adb`；CP5A Android 通过 USB ADB 验证 Root）
- `POST /api/plan`、`POST /api/apply`（requires `packageInstall`）
- `POST /api/import`、`POST /api/import-bundled`（requires `packageImport`）
- `POST /api/engineering`、`POST /api/recover`（requires `packageInstall`）
- `POST /api/native-log`（requires `nativeExtension`）
- `POST /api/diagnostics`（本版新增，requires `diagnosticsExport`）
- `POST /api/shutdown`（requires `shutdown`）

服务端按表校验：未知路由返回 404 `route_unavailable`；能力不满足返回 404 `capability_unavailable` 并带 `missing_capabilities`。所有 `/api` 响应增加 `contract_version: 1`；错误响应统一为 `{error, code, contract_version}`。

`POST /api/diagnostics`：接收前端生成的诊断 JSON（≤1MB），写入 `--diagnostics-dir`（默认 `prep-state/diagnostics`），返回 `{ok, name, path}`。macOS 浏览器仍走本地下载；Android WebView 使用该接口保存文件。

## 4. 前端改动

`workbench/web/app.js`：

- 启动时请求 `GET /api/capabilities`，失败时回退到 macOS 全能力表（兼容旧后端）。
- 新增 `cap()` / `applyCapabilities()`；隐藏/显示只依据 capability，不判断平台名称或 user agent。
- `edl=false` 时隐藏解锁、启动验证、身份绑定、修复、重置、恢复区和 userdata 高风险区，并在设备状态卡显示能力说明。
- `packageInstall=false` 时隐藏“扩展包”标签页；`packageImport=false` 时隐藏导入表单；`shutdown=false` 隐藏退出；`diagnosticsExport=false` 隐藏导出。
- `download=false` 时诊断导出改为 `POST /api/diagnostics`；`clipboard` 失败时用 textarea + `execCommand` 回退。
- 诊断 JSON 增加 `platform` 块（平台、合约版本、app 版本、web-dist hash、能力表）。
- `apiResponse` 增加默认参数，修复无 options 调用。

`workbench/web/index.html` / `style.css`：

- 新增 `#capability-note`（能力限制说明，默认隐藏）与 `#edl-read` 只读备份面板（`edlRead` capability 控制）。
- `edlRead=true` 且检测到 9008 时显示“读取并备份（只读）”按钮；结果展示分区、SHA-256 与保存目录。
- viewport 增加 `viewport-fit=cover`、`theme-color`。
- 安全区（`env(safe-area-inset-*)`）、44px 触控目标、Android 手竖屏/横屏布局、横向 tab 滚动、无 hover 依赖。
- 现有五套浏览器回归与新增 Android 模拟回归通过。

## 5. web-dist 与 hash

新增 [`workbench/build-web-dist.mjs`](../workbench/build-web-dist.mjs)：

```bash
node workbench/build-web-dist.mjs [输出目录]
# 默认 dist/web-dist，输出 manifest.json + 三个静态文件
```

产物确定性：无时间戳、文件排序、逐文件 SHA-256、聚合 `web_dist_sha256`。服务端新增 `--web-dist <dir>` 直接从构建产物提供页面，并把 hash 放进 `/api/capabilities.web_dist_sha256`；DMG/APK 打包必须使用同一个 hash。

当前构建：

```text
contract_version: 1
files: app.js / index.html / style.css
web_dist_sha256: 8f629c78ab8c24d6cc1ceba596451194328146c597d33cb9dc3d2d6543270b5b
```

改动前端后必须重新构建；`tests/test_web_dist.mjs` 会检测 `dist/web-dist` 是否落后于 `workbench/web`。

## 6. 服务端新增参数

`workbench/local-server.mjs`：

- `--platform macos|android|linux`：选择 capability 默认表（默认按宿主平台，macOS 开发机为 macos）。
- `--capabilities-file <json>`：测试用覆盖，只允许覆盖已知 capability 且必须布尔。
- `--web-dist <dir>`：从构建产物提供页面，读取 `manifest.json` 的 hash。
- `--diagnostics-dir <dir>`：诊断文件保存目录。

以上参数只影响能力/静态资源路径，不改变现有 macOS 设备流程。

## 7. 验收结果

已跑：

- `node tests/test_contract.mjs`：合约版本、15 个 capability、23 条路由、平台默认表、能力覆盖与路由能力缺口；断言前端不嗅探 user agent。
- `node tests/test_web_dist.mjs`：两次构建字节一致、manifest hash 可重算、与 `workbench/web` 源文件一致、`dist/web-dist` 不落后。
- `A5_PLAYWRIGHT=... node tests/workbench_capabilities_browser.mjs`：同一前端在模拟 macOS 与模拟 Android 能力下加载；Android 隐藏 EDL/扩展包动作、显示能力说明、412×915 无横向溢出、`/api/plan` 返回 `capability_unavailable`、无 pageerror。
- `A5_PLAYWRIGHT=... node tests/workbench_browser.mjs`：主流程回归通过。
- `cd tests && python3 -B -m unittest test_workbench_web test_workbench_bridge`：5 项通过。

其余 EDL/Root/Session/Native 浏览器套件在后台回归（结果另行记录在回执/CHANGELOG）。

## 8. 已知限制与后续

- Android 后端尚在 CP2 并行实现；在它落地前，`--platform android` 只用于前端模拟回归。
- `capabilities` 的 `flash` 当前只是展示开关；macOS 的真实写入能力仍由既有 `edl`/`prepare` 流程决定。
- Android WebView 的文件选择、下载/分享、剪贴板真实行为需要 CP2 真机验证；本版只提供回退路径。
- `web-dist` 中目前只有三个静态文件；后续新增资源必须同步 manifest 和打包脚本。
- CP6 发布前需要把同一个 `web_dist_sha256` 写入 DMG/APK 的 release 记录。
