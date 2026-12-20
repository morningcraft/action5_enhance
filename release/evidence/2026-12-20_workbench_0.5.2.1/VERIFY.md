# 0.5.2.1 构建与验证记录

日期：2026-12-20；工作区：workbench-i18n-cloud；分支：fix/workbench-macos-wkui-delegate-20261220；代码提交 74dc6a4（构建前）。

## 产物

- `dist/macos/Action5-Workbench-0.5.2.1-2026-12-20-macOS.dmg`
- 107,605,048 bytes
- SHA-256 `5f87232808f5ee156531509bb7e9239c2dce19b641e132ca0407eda95889ece2`
- CFBundleShortVersionString `0.5.2.1`，CFBundleVersion `2`；ad-hoc 签名，未公证。
- web_dist_sha256 `336ef5e04952292ce9fb64edb45ee6213f00310284de31ab519fe6ed7ce911c4`。

## 构建命令

```sh
A5_VERSION=0.5.2.1 A5_RELEASE_DATE=2026-12-20 A5_BUILD_NUMBER=2 A5_SIGN_IDENTITY=- bash workbench/macos/build.sh
```

## 验证结果

- `node workbench/macos/smoke-test.mjs --no-build` → PASS（含确认框 smoke、挂载前的 app smoke 与 headless smoke）。
- `node tests/test_web_dist.mjs` → PASS。
- `python3 -m unittest tests.test_workbench_web` → 3/3 OK。
- `node tests/workbench_root_browser.mjs` → PASS（首次初始化/未 show verify-boot、fresh 初始模式为 Extensions 的 fixture 断言、解锁后 verify-boot、qdl 只读守卫）。
- `node workbench/verify-release.mjs --macos-only --expect-version 0.5.2.1 --dmg ... --report ... --emit-manifest ...` → `pass=12 warn=2 fail=0`。
  - warn 仅为 ad-hoc 签名与 Gatekeeper rejected（未公证的已知边界）。
  - macOS-only 模式跳过 APK/跨平台一致性检查，因为本次不重发 Android APK。
- 实际 App（A5_CAMERA 空状态 override）打开“导出诊断”后看到 NSAlert 确认框：消息"将生成一份本地诊断文本…继续？"及“取消/继续”按钮；未点写入或解锁操作。
- 审计中先确认无 delegate 的 `window.confirm()` 探针返回 0、加 WKUIDelegate 后返回 1（独立 Swift/WKWebView 探针）。

复核文件：本目录 verify.json、manifest.json（原始报告副本）。
