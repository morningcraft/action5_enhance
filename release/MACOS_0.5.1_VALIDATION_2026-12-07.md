# macOS 0.5.1 构建与测试验证（2026-12-07）

> **二轮重建（2026-12-08 00:05）**：新增 macOS ADB 预检（`AdbEnvironment.swift`）与启动期退出修复；DMG 更新为 `4a41737d64f1906ce235af0c4950a1941959fedb9c9c938a273b598b7712c37f`（106,743,036 B），app `70607be2…`；UI 优化轮后 DMG 最终为 `4a41737d…`（web `e4e19876…`），smoke PASS、verify-release **22 pass/3 warn/0 fail**。下文为原始构建记录。

- 构建：`A5_VERSION=0.5.1 A5_RELEASE_DATE=2026-12-07 ./workbench/macos/build.sh`（22:50 完成）
- DMG：`dist/macos/Action5-Workbench-0.5.1-2026-12-07-macOS.dmg`  
  SHA-256 `680c8edf840320e841881350ec581f650353f403aca693933c0b1e9bb521ccce`（106,911,416 B）
- App 可执行：`Action5 Workbench.app/Contents/MacOS/Action5Workbench` SHA-256 `069a277142843a2e4a776fbcacd3feb86b38eb61e004a846ac3005ec94307c79`
- 版本：bundle 0.5.1 (1)，minSystem 13.0；web-dist `e4e19876eb55e29c01dbdd16bd6015fe9260bbf576945d23cb2e2a853329c5af`

## 验证结果

| 项 | 结果 |
|---|---|
| macOS smoke（构建 app） | **PASS**（windowed WKWebView + headless 两条路径，capabilities/contract/web hash/退出清理均通过） |
| macOS smoke（挂载 DMG 内 app） | **PASS**（DMG 分发形态同样通过） |
| verify-release（APK+DMG） | **pass=20 warn=4 fail=0** |
| Node cloud catalog/source 测试 | **17/17 pass** |
| DMG hdiutil verify / codesign --verify | PASS（adhoc） |
| spctl | rejected（ad-hoc 未公证，预期） |
| 双平台 web_dist / contract / 版本一致 | PASS（APK 与 DMG 均 0.5.1、web e4e19876、contract 1） |

## 已知 warn（非本轮回归）

- APK 为 Android Debug 签名；公开分发前需确认发布密钥策略。
- APK 内置 Firehose loader（用户已同意本地打包；公开再分发许可风险由发布方承担）。
- macOS ad-hoc 签名、未 hardened runtime、未公证 → spctl rejected 属预期。

## 产物位置

- `dist/macos/Action5 Workbench.app`
- `dist/macos/Action5-Workbench-0.5.1-2026-12-07-macOS.dmg`
- `dist/macos/verify-0.5.1.json`（逐项报告）
- `dist/macos/release-manifest-0.5.1.json`（发布清单）
