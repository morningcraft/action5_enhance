# 发布文档索引

## 当前版本

- **Workbench 0.5.2.1（2026-12-20，macOS 热修）**：修复 macOS WKWebView 缺 WKUIDelegate 导致解锁确认框不弹、点击无响应；并修复 fresh 9008 误显示 verify-boot。仅重发 macOS，Android 0.5.2 保持最新；[GitHub Release v0.5.2.1](https://github.com/morningcraft/action5_enhance/releases/tag/v0.5.2.1)，Cloudflare https://download.morningcraft.cc/action_enhance/workbench/0.5.2.1/；[发布说明](RELEASE_NOTES_0.5.2.1_2026-12-20.md) · [发布回执](WORKBENCH_0.5.2.1_RELEASE_RECEIPT_2026-12-20.md)。
- **Workbench 0.5.2（2026-12-09）**：中英文 UI + Cloudflare 兜底；APK `f66e20bf…` / DMG `2d7972bd…`；[GitHub Release v0.5.2](https://github.com/morningcraft/action5_enhance/releases/tag/v0.5.2)
- Cloudflare R2 镜像：0.5.2 已上传到 https://download.morningcraft.cc/action_enhance/workbench/0.5.2/；catalog 在 .../catalog/v1/
- 发布路径与 Cloudflare 兜底准则（2026-12-09）：[RELEASE_ARTIFACT_PATHS_AND_FALLBACK_2026-12-09.md](RELEASE_ARTIFACT_PATHS_AND_FALLBACK_2026-12-09.md)。以后每次发版必须 GitHub + Cloudflare 双发，Workbench 与各扩展使用独立版本路径。
- Workbench 多语言：中文/英文自动识别 + 顶栏切换，见 workbench/web/i18n.js。
- 0.5.1 修复 Android 全新 Root 首装扩展失败（foundation 免签边界 + 0.4.1 缺 capability 公钥），构建链按审计加固；APK 已改为 v3.2 hybrid 正式签名（EC P-384 + ML-DSA-65）
- 签名密钥备份：`/Users/raven/dev/backups/action5_enhance/keys-2026-12-08/`；说明见 [ANDROID_SIGNING.md](ANDROID_SIGNING.md)
- GitHub：https://github.com/morningcraft/action5_enhance
- Release：https://github.com/morningcraft/action5_enhance/releases/tag/v0.5.1
- 交接与测试群状态：[OPEN_SOURCE_RELEASE_0.4.0_2026-12-02.md](OPEN_SOURCE_RELEASE_0.4.0_2026-12-02.md)

当前产物、SHA-256 和分发方式以交接文档与 `artifacts/README.md` 为准。

下一阶段未完成/未验证事项与优先级：[NEXT_PLAN_2026-12-02.md](NEXT_PLAN_2026-12-02.md)。

B 站视频工具调研：[BILIBILI_VIDEO_RESEARCH_2026-12-02.md](BILIBILI_VIDEO_RESEARCH_2026-12-02.md)。

macOS 同类问题审计：[MACOS_AUDIT_0.4.1_2026-12-02.md](MACOS_AUDIT_0.4.1_2026-12-02.md)。

在线能力包目录建议：[ONLINE_CAPABILITY_CATALOG_PLAN_2026-12-02.md](ONLINE_CAPABILITY_CATALOG_PLAN_2026-12-02.md)。

0.5 能力包上云规划：[PLAN_0.5_CLOUD_PACKAGES_2026-12-02.md](PLAN_0.5_CLOUD_PACKAGES_2026-12-02.md)。

个人主页规划：[PLAN_PERSONAL_SITE_MORNINGCRAFT_2026-12-02.md](PLAN_PERSONAL_SITE_MORNINGCRAFT_2026-12-02.md)。

## 历史文档

`RELEASE_NOTES_2026-12-02.md`、CP0–CP6 说明和 target/SD 文档保留为历史记录，不再代表当前发布状态。
