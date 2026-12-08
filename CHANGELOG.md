## 2026-12-09 — photo-enhance 0.4.14：DNG 2x 裁切

- 新增 JPEG+RAW 2x 的 DNG CFA 中央裁切：本轮只覆盖 L 16:9，8000×4512→4000×2256（窗口 2000,1128）；L 4:3 DNG 继续全幅，未改。
- DNG 更新 ImageWidth/ImageLength、ActiveArea、DefaultCropOrigin/Size、StripByteCounts/RowsPerStrip，CFA 相位保持；Exif DigitalZoomRatio=2、35mm=24mm。
- 实现为 stock DNG writer 返回后的原子后处理：复制到同目录临时文件 → 裁 CFA/改 TIFF 标签 → fsync → rename；失败保留原 DNG。
- 1x、L4:3 与 1:1/2.39:1 不裁 DNG；1:1/2.39:1 仍只处理 JPEG/取景。
- 包布局保持原 PHOTO 20 文件，DNG 裁切逻辑并入 encode_frame.py，不新增包内文件，Workbench 0.5.2 可直接安装。
- 验证：离线样本裁切后 CFA 行字节比对通过；相机端 Python 脚本在 SD 样本上通过；C hook 编译通过；**2026-12-09 真机 L16:9 2x+JPEG+RAW 拍摄通过**：DNG 0888 为 4000×2256、ActiveArea 0 0 2256 4000、DigitalZoom=2、35mm=24，日志 DNG_CROP_2X result=0；回执 release/evidence/2026-12-09_dng_2x/RESULT.md。
- 发布包：SHA-256 db03149c5c0d68d12a97df58bb3d327b5b5b16bb5131e54ce492228ad2537780；GitHub ext-photo-enhance-v0.4.14 / Cloudflare / action_enhance/catalog/v1；小米 14 Workbench 0.5.2 在线检查、导入、安装已验证。

## 2026-12-08 — photo-enhance：L 16:9 2x 裁切（离线 + 真机）

- 新增 L 16:9 L 档中央 2x：8000×4512 → 4000×2256，窗口 2000,1128；沿用 L 4:3 的逐像素中央裁切，不插值、不改 sensor mode。
- 按钮/门控：guard 的 2x eligible 从仅 L 4:3 扩到 L 4:3 + L 16:9；1:1/2.39:1 仍只允许 L 4:3。GUI 复用原 4:3 的 1x/2x 内联按钮与触摸映射。
- 元数据：EXIF PixelX/YDimension 改为 4000×2256；保留原厂 Orientation（竖拍 Orientation=6/8 不变）；DigitalZoomRatio=2；35mm 等效=24mm。DNG 仍全幅，DNG 预览修正允许 8000×4512 源。
- 兼容：L 4:3 2x、LUT 1x/2x、1:1/2.39:1 路径保持原几何；L 16:9 LUT 全幅保持 8000×4512。
- 验证（离线）：L169 样张 EXIF 为 8000×4512/Orientation 6/35mm 12mm/DigitalZoom 1；补丁后 4000×2256/Orientation 6/35mm 24mm/DigitalZoom 2。L43 样张补丁后 3648×2736/Orientation 1/35mm 24mm/DigitalZoom 2。新 host test `tests/test_photo_geometry.py` 通过；standalone 构建 `liba5_2x_native/camera/gui` 通过。
- 真机（2026-12-08，实验机 A535E1B8，L16:9）：按钮 1x↔2x 双屏同步；横拍 2x 4000×2256/Orientation 1，竖拍 2x 4000×2256/Orientation 6，DigitalZoom=2、35mm=24；1x 8000×4512/Orientation 1/6、12mm；LUT 大师-兰 40% 元数据正常；runtime format=4/crop=4。证据 action5/notes/evidence/2026-12-08_photo_l169_2x_device/RESULT.md。
- 后续真机：stock L16:9 2x（关 LUT）4000×2256/Orientation 6/DigitalZoom 2、无 LUT 注释；L4:3 2x/1x 3648×2736 / 7296×5472；L16:9 2x+JPEG+RAW：JPG 4000×2256，DNG 全幅 8000×4512，内部预览 160×90/1280×720。
- 取景缺陷：用户反馈切回 16:9 后按钮文字变而取景不变；根因 preview_hook 只接受 4:3 且没有主动 pump。已恢复 50ms source pump 并加 16:9 判据，0.4.8 日志 APPLY 1280×720→640×360/恢复全幅。
- 审计修复：L4:3/L16:9 均沿用原厂 L Burst（16:9 四档 20/20 于 0.4.10 实测）；L169 job 的 LUT 格式一致性检查；1:1/2.39 菜单保持旧行为。
- 0.4.12：2x Burst+LUT 四档 20/20（LUT 48–60ms/帧）；1x Burst 仍不套 LUT（LUT+编码约 500ms > 最快帧间隔，实测 JOB_COLLISION/RETURN_FALLBACK）；LUT 线程改 8。
- 0.4.13：同场景 4/8 线程 A/B 显示无稳定收益（1x JOB 4 线程约 437ms vs 8 线程约 448ms；2x 约 145ms vs 138ms，均在噪声内），回退 4 线程；保留 2x Burst+LUT。
- NEON/O3 小原型：同帧 4 线程、输出 sha256 一致；16:9 36MP 的 LUT 约 152→140ms，4:3 40MP 约 126→124ms，只有约 3–6% 收益；palette/scatter 内存访问占主导，暂不把 NEON 写进包。
- LUT palette/scatter 细化 profile（4 线程，自然 NV12）：16:9 36MP 总约 130–133ms（load 1.5–6.4、read 23–27、palette_build 44.6–44.8、scatter 41.6–44.5、write 14–15）；4:3 40MP 总约 119–126ms（palette_build 29.6–30.5、scatter 37.6–39.6、read/write 43–54）。两路径均为 palette；NEON 可优化段有限，优先看 palette 退化与 JPEG 编码/上游。
- 宿主 AOD 门：面板 AOD_Status 可在 GUI liveview 时仍为 ON，device_services.prepare_idle_aod_exit 改为固定 software wake 后重检，避免误报；不是 A5 CLI。
- 分支：`feat/photo-enhance-2x-169`。

## 0.5.1 — 2026-12-07

- 修复 Android 全新 Root 后首次安装扩展失败的两个独立问题（粉丝 0.4.1 诊断包定位）：
  1. `能力包缺少签名：foundation`：`apply()` 现在允许随包默认包（foundation/a5CLI，按 `assets/a5-packages/build.json` SHA-256 固定、无单独 Ed25519 签名）直接安装，其他包仍必须验签。
  2. `随包能力包验签失败`：0.4.1 APK 缺 `a5-host/capability-release-public.pem`，而 photo-enhance 0.4.4 的随包签名由 capability 私钥签发；0.5.1 同时打包双公钥并逐把尝试验签。
- 构建期防回归（0.5.1 审计后加固）：Android 构建强制重建 `dist/web-dist`；`A5_VERSION`/`A5_RELEASE_DATE` 必填并断言 APK versionName/versionCode；同名产物默认拒绝覆盖；Node Ed25519 门禁 `tools/verify-bundled-packages.mjs` 校验 build.json.sig、默认包 release 签名、可选包双钥任一签名与素材 SHA（不依赖 OpenSSL 3、不静默跳过）。`PackageCatalog` 校验 protocol=2 与默认包齐全；`installSignature()` 改为包自带签名优先，旧 profile 导入记录不再阻断随包 optional。
- 版本：versionName `0.5.1` / versionCode `202612071`；前端标识同步“0.5.1 技术预览”，共享 `web-dist` 重建（`328983e6…`）。
- 回归：新增 `PackageDefaultsInstallTest`（6 项）；全量 JVM **245 tests，0 failures / 0 errors**。
- 候选 APK：`dist/android/Action5Workbench-0.5.1-2026-12-07-public.apk`，SHA-256 `a129a6e0a26847392c3825442025c9b020c9f508d9edf9ef8c34c397c2255572`，证书同 0.4.1/0.5.0，可覆盖安装。
- macOS 0.5.1 已重建并验证：DMG `680c8edf840320e841881350ec581f650353f403aca693933c0b1e9bb521ccce`（106,911,416 B），smoke（app + 挂载 DMG）PASS、verify-release 20 pass/4 warn/0 fail、Node cloud 17/17；记录见 `release/MACOS_0.5.1_VALIDATION_2026-12-07.md`。
- 在线能力包：0.5.0 的 GitHub 目录/下载/导入机制原样继承；0.5.1 Release 需同时上传 `catalog.json(+.sig)` 与两个可选包(+.sig) 并刷新 raw fallback，清单见 `release/CLOUD_RELEASE_CHECKLIST_0.5.1_2026-12-07.md`（资产预览已生成，未上传）。
- 支持记录 / 发布说明：`release/SUPPORT_ANDROID_INSTALL_2026-12-07.md`、`release/RELEASE_NOTES_0.5.1_2026-12-07.md`。

## 0.5.0 — 2026-12-07

- 能力包版本检查/安装切换到 GitHub Release + raw fallback，不再依赖个人站。
- Node/macOS/Android 共享在线目录协议：签名先于解析、30 天有效期、缓存/离线回退、手动重定向、host allowlist、多镜像、SHA-256 + 包签名。
- 在线目录只包含可导入的可选包：photo-enhance、devtools-ui；Foundation/a5CLI 保持随包默认。
- Android 原生 `/api/cloud/*` 与在线面板；外网仅 HTTPS，明文仅 loopback。
- 新增 `CLI_LEGACY`（11 项）/`CLI_041`（12 项）版本化布局。
- 0.5.0 APK `cf4e47fa…`，DMG `2b41d78c…`；macOS smoke PASS，Android JVM 239 项通过。
- a5CLI 仍 0.4.0：旧 release 私钥不在本机，0.4.1 留待后续。

# Changelog

## 0.4.1 — 2026-12-03

### 相机与影像

- photo-enhance 更新到 0.4.4。
- 修复 LUT 菜单文字异常：名称改用 LUT 文件名，不再受 `.cube` 的 `TITLE` 元数据污染；`大师-兰`、`大师-竹` 等不再出现 `3`、乱码或方框。
- 修复 LUT 菜单 Off 后无法重新进入/选中的回退问题：上次样式缺失或不可见时选择第一项可见样式。
- QS 连续切换模式后的语音延迟与前屏只有 liveview、无 icon/触摸是同一问题：前屏 GUI 启动卡在 `GUI_READY`/`GUI_SHOW_SLOT`，没有完成 `GUI_PAGE`。camera lifecycle 现在检测并自动重启 `sub_gui`，等待前屏页面挂载后再判定成功。

### 工作台

- Android 随包能力直接勾选，不再要求手动导入随包 optional 包。
- 修复 Android 无设备/无 Root 时顶部显示原始 JSON 的问题，改为正常的“等待相机连接”。
- Root/扩展包状态自动刷新；安装、卸载、回退后相机重启并自动等待重连。
- 9008 写入前校验目标序列号；空序列号拒绝写入；ADB 首次安装失败、USB 角色错误、C-to-C 主从反接给出明确提示。
- 诊断导出保存到 `Download/Action5Workbench/`，提示缩短。
- macOS 启动自动导入随包 optional 能力，使用 release + capability 两把公钥验签。
- 修复 Workbench 0.4.1 Android 包生命周期中，相机重启后前屏 GUI 未就绪导致安装被误判失败的问题。

### 发布产物

```text
APK 4e29f9c306d57e40b6f27986e8d1c633451a7f57d06a99bd0d32a0d7bb3b5e7b
DMG 7cb60eb2180ec3267a96cb84cce018645996afcf6a1564031fd8ded4f0cd775a
```

APK 内含 Foundation 0.4.2、a5CLI 0.4.0、photo-enhance 0.4.4、devtools-ui 0.4.0。

### 已知边界

- `ui-render` 离屏 GUI 捕获默认禁用；屏幕冻结与其高度相关，尚未作为稳定功能发布。
- a5CLI 0.4.1 诊断增强（`ui-action`、动态屏幕捕获）未纳入本版，仍为 a5CLI 0.4.0。
- macOS 未使用 Developer ID 公证；首次打开按 README 的 Gatekeeper 说明处理。
- Android EDL 写入仍需按设备准备页确认，userdata 默认不写。
