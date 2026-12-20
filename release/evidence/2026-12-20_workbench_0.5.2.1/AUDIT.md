# 0.5.2.1 发布前独立代码审计

日期：2026-12-20；工作区：workbench-i18n-cloud；基线：9810fb0（基于 204d4b7 / v0.5.2）。
审计由独立子 Agent `macos-0521-audit` 完成，只读；随后做了一次修复复核。

## 第一轮结论

**WARN — 未发现阻塞发布的问题。**（无 blocker）

### 发现

- **H1（high，发布门禁）**：`tests/test_workbench_web.py` 仍断言 0.5.1 文案；`tests/test_web_dist.mjs` 的 manifest 文件清单漏了 i18n.js。是 0.5.2 已存在的过期测试。已修。
- **M1（medium）**：`applyCapabilities()` 在 `renderPrepare()` 后再次把 `prepare-verify-boot` 的 hidden 设为 false（EDL 能力为 true），导致首屏短暂出现禁用按钮；原新增断言在 identify 之后采样，漏测。已修：capability 循环不再碰该按钮，HTML 加初始 hidden，断言前移到初始化后/identify 前。
- **L1（low）**：`chooseInitialMode()` 仍使用原始 boot.status，无会话默认 pending 会让已有 Root ADB 的 fresh 状态留在设备状态页。已修：抽出 bootState() 共用；`hasProgress` 仅在有实际准备进度时把默认 pending 算作活动。
- **N1（nit）**：`showAlert` 将未知 response clamp 到第一个按钮；NSAlert 的取消按钮没有 Esc。已修：新增 `confirmAlert`，只有 `.alertFirstButtonReturn` 才返回 true；取消按钮 keyEquivalent 设为 Esc。
- **L2（low）**：smoke 的 smokeMode 自动确认绕过真实 NSAlert，只证明 delegate→true；建议至少人工打开真实确认框。已人工打开确认框看到正确文案与“继续/取消”按钮。
- **L3（low）**：0.5.2.1 版本号散落多处，忘记改会报告错误版本。已 bump macOS 相关入口与共享版本文案；Android 维持 0.5.2（本版不重发 APK）。
- 额外：`verify-release` 原设计要求 APK 与双平台同版本；macOS-only 必须 `--macos-only`，并补了 `--expect-version`、禁止与 `--apk` 同用。
- 额外：`renderAppVersion()` 旧 regex 不能完整匹配 0.5.2.1（只能显示 v0.5.2）；已改 `\d+(?:\.\d+)+`。

## 复核（修复后）

**WARN — 未发现新 blocker。** 复核确认 H1 已修；M1/N1 修到；L1 仍有默认 pending 参与 activeFlight（已按复核继续修 hasProgress）；verify-release 的 macOS-only 门禁逻辑方向正确，但补了 expected-version 检查。

## 已验证范围（审计期间）

- Swift CLT 编译（AppKit/WebKit，arm64 macOS 13 目标）exit 0。
- 临时 app smoke PASS（含 window.confirm）。
- `A5_PLAYWRIGHT=... node tests/workbench_root_browser.mjs` PASS。
- `python3 -m unittest tests.test_workbench_web` 原本 2 failures（H1），已修后 3/3 OK。
- `node tests/test_web_dist.mjs` 原本失败，已修后 PASS。
- 确认 Android `WorkbenchWebChromeClient.onJsConfirm` 已实现，macOS 缺陷不影响 Android 0.5.2。
