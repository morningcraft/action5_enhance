# Action 5 Workbench 0.5.2.1（macOS 热修）

发布日期：2026-12-20

## 下载

- macOS：Action5-Workbench-0.5.2.1-2026-12-20-macOS.dmg（ad-hoc 签名、未公证）
- 校验：SHA256SUMS-0.5.2.1.txt
- 目录/签名：catalog.json、catalog.json.sig
- Android：本版**不重发 APK**，继续使用 0.5.2 发布产物（Action5Workbench-0.5.2-2026-12-09-public.apk）。

GitHub：https://github.com/morningcraft/action5_enhance/releases/tag/v0.5.2.1
Cloudflare：https://download.morningcraft.cc/action_enhance/workbench/0.5.2.1/index.html

## 本版变化

- **修复 macOS 解锁按钮点击无反应**：macOS WKWebView 没有设置 `WKUIDelegate`，`window.confirm()` 在无 delegate 时静默返回 false；解锁按钮先调用确认框，于是不会发出 `/api/prepare/unlock`。已为 macOS App 补上 `WKUIDelegate` 的 JS confirm/alert 实现，用户确认后才会继续写入；关闭或 Esc 按取消处理。
- **修复首屏错误的 verify-boot 400**：bridge 在没有 boot_session 时也默认返回 `boot_verification.status=pending`；旧前端因此显示“重新检测启动状态”，点击后请求 verify-boot 并报 `no preparation or restore session is awaiting boot verification`。现在无会话时显示“启动验证：尚未开始”，隐藏该按钮；存在解锁/恢复会话后才显示可用的重新检测入口。
- 修复全新 Root ADB 相机在初始工作模式选择时因默认 `pending` 留在设备状态页的问题；无会话且扩展包就绪时进入“扩展包”。
- 修复 `verify-release` 的 macOS-only 发布校验入口（`--macos-only`、`--expect-version`）；补全 4 段版本号在前端 footer 的显示。
- 同步 0.5.2.1 版本标识到 macOS 启动脚本、local-server、共享前端文案与版本翻译。

## 验证

- macOS app smoke：PASS（含 `window.confirm()` inside WKWebView 回归）。
- `node tests/test_web_dist.mjs`：PASS；`python3 -m unittest tests.test_workbench_web`：3/3 PASS。
- `node tests/workbench_root_browser.mjs`：PASS（覆盖 fresh 9008 不显示 verify-boot、初始工作模式、unlock→verify-boot 成功路径、900e 只读守卫）。
- `node workbench/verify-release.mjs --macos-only --expect-version 0.5.2.1`：pass=12 warn=2 fail=0；2 个 warn 是 ad-hoc 签名/未公证的已知边界。
- 实际 NSAlert 确认框已人工打开验证（“继续/取消”按钮文案与消息可见）；详情见 release/evidence/2026-12-20_workbench_0.5.2.1/。
- 共享前端 web_dist_sha256：336ef5e04952292ce9fb64edb45ee6213f00310284de31ab519fe6ed7ce911c4。
- DMG SHA-256：5f87232808f5ee156531509bb7e9239c2dce19b641e132ca0407eda95889ece2。

## 已知边界

- macOS App 为 ad-hoc 签名、未公证；Gatekeeper 会提示，需右键打开。
- 本版是 macOS 客户端热修；不改相机侧 Foundation/a5CLI/photo-enhance/devtools-ui 包版本，也不重发 Android APK。
- 原始诊断/日志字段可能保留中文原文。
