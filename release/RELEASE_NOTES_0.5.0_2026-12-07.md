# Action 5 Workbench 0.5.0

外发日期：2026-12-07

## 下载

- `Action5Workbench-0.5.0-2026-12-07-public.apk`
  - SHA-256: `cf4e47fa7adbe6460ec59fd8be184db076ced34609d57337a70e819ea0a41767`
- `Action5-Workbench-0.5.0-2026-12-07-macOS.dmg`
  - SHA-256: `2b41d78c09a040f25300ae78326474a7c3628bebef76adf6003e47360d8a195f`

## 这一版做了什么

### 在线能力包目录

- 新增 GitHub 版本目录：工作台可检查可选能力包版本；
- 默认源为 GitHub Release 资产，raw 为备用源；
- 不再依赖个人站；
- catalog 用项目 Ed25519 公钥验签，包继续走 SHA-256 + 包签名；
- catalog 30 天有效；断网/主源不可达时回退缓存或本地随包能力；
- 下载完成后只导入本地可用包，仍需用户在现有安装流程确认，不会自动安装。

可在线导入的可选包：

- `photo-enhance`
- `devtools-ui`

Foundation 和 a5CLI 是随包默认能力，不通过在线 catalog 导入。

### Android

- 原生实现在线目录检查、缓存、下载、验签和导入；
- 新增 `cloud` capability 与四条 `/api/cloud/*` 路由；
- 外网只允许 HTTPS，明文只放行 `127.0.0.1`/`localhost`；
- 版本号 `0.5.0`，versionCode `202612070`。

### macOS

- 共享 Node API 接入同一套在线目录；
- 共享前端增加最小在线能力包面板；
- DMG 0.5.0 构建、ad-hoc 签名；**未做 Developer ID 公证**。

## 验证

- Node catalog/source tests: 17/17；
- contract: 28 routes / 16 capabilities；
- Android JVM: 239 tests，0 failures/errors；
- Android `CloudSourceTest`：4/4；
- 真实 a5CLI 0.4.0 `load_archive`：11 项通过；
- macOS smoke：PASS；
- APK 已安装 Xiaomi 14，`/api/capabilities` 显示 `cloud:true`，`/api/cloud/status` 正常返回空缓存；
- 公网 catalog/包下载尚未在本轮做（Release 发布后由工作台实际拉取）。

## 已知边界/例外

- **a5CLI 仍为 0.4.0**：0.4.1 的 packages/build 重签需要旧 `release-public.pem` 对应私钥；该私钥当前不在本机。版本化 `CLI_LEGACY`/`CLI_041` 布局已预置，留待后续。
- 相机侧安装/卸载/回退、EDL 只读和真实包更新尚未在 0.5.0 构建上复测；本轮只做软件/构建/单元与 macOS smoke，按用户安排后续真机验收。
- macOS 未使用 Developer ID 签名/公证；首次打开按 README 处理 Gatekeeper。
- `ui-render` 离屏 GUI 捕获仍禁用，不进入本版。
- 口袋内 snapshot 的 `shutter_key` 硬件问题独立记录，与本版软件无关。

## 升级

- Android：覆盖安装 0.5.0；原设置和包状态保留。
- macOS：替换 App；原有数据目录保留。
- 0.4.1 仍可作为回退版本。
