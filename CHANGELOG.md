## 0.5.0 — 2026-12-07

- 能力包版本检查/安装切换到 GitHub Release + raw fallback，不再依赖个人站。
- Node/macOS/Android 共享在线目录协议：签名先于解析、30 天有效期、缓存/离线回退、手动重定向、host allowlist、多镜像、SHA-256 + 包签名。
- 在线目录只包含可导入的可选包：photo-enhance、devtools-ui；Foundation/a5CLI 保持随包默认。
- Android 原生 `/api/cloud/*` 与在线面板；外网仅 HTTPS，明文仅 loopback。
- 新增 `CLI_LEGACY`（11 项）/`CLI_041`（12 项）版本化布局。
- 0.5.0 APK `cf4e47fa…`，DMG `2b41d78c…`；macOS smoke PASS，Android JVM 238 项通过。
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
