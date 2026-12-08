# Action 5 Workbench 0.5.2

发布日期：2026-12-09

## 下载

- macOS：Action5-Workbench-0.5.2-2026-12-09-macOS.dmg（ad-hoc 签名、未公证）
- Android：Action5Workbench-0.5.2-2026-12-09-public.apk（v3.2 hybrid 签名）
- 目录/签名：catalog.json、catalog.json.sig
- 校验：SHA256SUMS-0.5.2.txt

GitHub：见 Release v0.5.2
Cloudflare：https://download.morningcraft.cc/action_enhance/workbench/0.5.2/index.html

## 本版变化

### Workbench 中英文

- 首次加入英文 UI；默认按系统语言自动选择中文/英文，顶栏 EN/ZH 可手动切换并持久化。
- 覆盖静态界面、设备状态、扩展包、在线目录、安装/卸载/回退确认、prepare/post-write 提示和主要错误信息。
- macOS/Android 实机验证中英文切换；Android APK 修复了 i18n.js 资产与静态路由。

### 在线目录兜底

- 在线扩展目录顺序：GitHub Release → Cloudflare catalog → GitHub raw。
- 新增 Cloudflare catalog 路径与 Cloudflare 版扩展 URL。
- 本次已把现有已签 0.5.1 catalog 和可选包镜像到 Cloudflare 新路径；Android 实机验证 GitHub 不可达时能从 Cloudflare 检查目录。
- 发布路径规范：Workbench/扩展均在 GitHub 与 Cloudflare 有独立版本路径；详见 release/RELEASE_ARTIFACT_PATHS_AND_FALLBACK_2026-12-09.md。

### 其他

- macOS 应用标题由“macOS 应用版”改为“macOS”。
- 未改变相机侧 Foundation/a5CLI/photo-enhance/devtools-ui 包版本；本版是 Workbench 客户端更新。

## 验证

- verify-release: pass=22 warn=3 fail=0。
- APK/DMG 使用同一 web_dist_sha256。
- Android Gradle JVM 测试 0 failures。
- macOS 系统中文默认、EN 切换实机截图；Android 默认中文、EN 切换实机截图。
- Cloudflare fallback Android 实测 source=download.morningcraft.cc，stale=false、expired=false。
- 回执：release/evidence/2026-12-09_workbench_i18n/RESULT.md。

## 已知边界

- macOS App 为 ad-hoc 签名、未公证；Gatekeeper 会提示，需右键打开。
- APK 内置 Qualcomm Firehose loader（按既有本地打包决定，公开再分发许可风险由发布方承担）。
- 原始诊断/日志字段可能保持中文原文；不改变诊断证据。
- 不改相机侧包版本；安装/卸载/回退行为沿用 0.5.1。
- Workbench 自身自动更新未实现；本版只提供手动下载与 Cloudflare 目录兜底。
