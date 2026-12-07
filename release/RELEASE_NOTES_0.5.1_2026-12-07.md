# Action 5 Workbench 0.5.1

发布日期：2026-12-08（已发布）  
Release：https://github.com/morningcraft/action5_enhance/releases/tag/v0.5.1

## 下载

- `Action5Workbench-0.5.1-2026-12-07-public.apk`
  - SHA-256: `90297a8fcb571223080cd73e3e2c3fd6625191b2754d0c489a0795676ee33344`
  - 大小 2,113,520 B；versionName `0.5.1` / versionCode `202612071`
  - **正式发布签名（非 Debug）**：APK Signature Scheme v3.2 hybrid（EC P-384 + ML-DSA-65），非 debuggable 的 release 构建
  - 旧 0.4.x / 0.5.0 / 0.5.1-debug 版本使用 Android Debug 证书，**不能覆盖升级**；首次安装需先卸载旧版（app 私有导入记录会丢，相机侧扩展不受影响）
  - Cloudflare R2 镜像（Cloudflare 自定义域）：
    - APK：https://download.morningcraft.cc/action_enhance/Action5Workbench-0.5.1-2026-12-07-public.apk
    - DMG：https://download.morningcraft.cc/action_enhance/Action5-Workbench-0.5.1-2026-12-07-macOS.dmg
    - SHA-256：https://download.morningcraft.cc/action_enhance/SHA256SUMS-0.5.1.txt
- `Action5-Workbench-0.5.1-2026-12-07-macOS.dmg`
  - SHA-256: `4a41737d64f1906ce235af0c4950a1941959fedb9c9c938a273b598b7712c37f`
  - 大小 106,743,036 B；0.5.1 重建并通过 macOS smoke（构建 app + 挂载 DMG 两种形态）、verify-release（22 pass/3 warn/0 fail）

## 这一版修了什么

面向“全新 Root 后第一次装扩展”的失败，修复两个独立问题：

1. **foundation 默认包无签名被强制验签**（`2e87cfd` 引入）
   - 现象：`能力包缺少签名：foundation`（`import_invalid`）。
   - 原因：`apply()` 要求所有包都有 Ed25519 签名，而 APK 内默认包 foundation/a5CLI 按设计只由 `assets/a5-packages/build.json` SHA-256 固定、没有单独签名。
   - 修复：`PackageService.installSignature()` 仅放行“随包默认包 + 无导入记录 + 无签名”，其余仍强制验签。
2. **0.4.1 缺 capability 公钥导致 photo-enhance 随包验签失败**
   - 现象：`随包能力包验签失败。`（`import_invalid`）。
   - 原因：0.4.1 的 `assets/a5-host/` 只有 `release-public.pem`，而 photo-enhance 0.4.4 的签名由 capability 私钥签发（`9f3319a` 起支持双公钥）。
   - 修复：0.5.x 起同时打包 `release-public.pem` 与 `capability-release-public.pem`，`ArchiveImporter` 依次尝试两把公钥。

## 正式发布签名（PQC hybrid v3.2）

- 0.5.1 公开 APK 已改为 **Android 17 APK Signature Scheme v3.2 hybrid**：
  - 经典层：EC P-384（legacy 签名证书，供 Android 16 及以下验证）；
  - PQC 层：ML-DSA-65；
  - 经典层与 PQC 层通过 signing certificate lineage 关联；Android 17+ 验证 hybrid 块，旧设备验证 v3.0/v2 经典块。
- 证书指纹（SHA-256）：
  - Legacy / v3.0 签名证书：`17c4ee2df21ada2680fbf9a51e910ee021503d33fcb48f58d64a4f5ef5ef7685`
  - Hybrid classical（EC P-384）：`447b3e58e2be00960e89f1b8c7d61cd2ebde40ba2bc0803698ae5a965fcc5e88`
  - Hybrid PQC（ML-DSA-65）：`ddf9d1b6c79ce663f7ab078b08c489421d4a2c87d8b0cfc2a78cd7bff7c41d4d`
- 构建要求：JDK 24+（本机 JDK 25）与 Android build-tools 37.0.0（apksigner 0.9）；签名材料在仓库外，构建命令 `A5_ANDROID_SIGN=hybrid`。
- 验证：`apksigner verify --verbose` 显示 v2/v3/v3.2 = true，V3.2 Hybrid Classical/PQC Signer 均存在；verify-release **22 pass / 3 warn / 0 fail**。
- 旧 debug 版不能覆盖安装；迁移、密钥备份与指纹登记见 [ANDROID_SIGNING.md](ANDROID_SIGNING.md)。

## 界面优化

- 设备状态页只保留 9008/EDL 提示；C-to-C/重连提示移到扩展包页（包括未 Root 的 gate 状态）。
- 检查更新按 APK/DMG 内置或已导入版本过滤：仅在线版本更新时显示“下载并导入”；全部同版本时显示“本地已是最新”，不再逐包显示冗余按钮。
- “工程界面开关”移到“工程界面能力包”同一行，安装后才出现，一个开关同时控制 Factory Mode 与二次下拉调试页。
- 文案：“选择要管理的内容”；扩展包描述改为“本地与在线”；Android 设备页按 EDL 能力显示“只备份/可写入解锁”，不再显示“只读、不会写入”。
- 修复 USB 状态消息被吞、状态详情标签（序列号）、成功提示配色、CSS 字体变量、多设备/USB 授权提示等。
- 共享前端 web_dist_sha256 更新为 `e4e19876…`；APK/DMG 已重建。

## 新增修复（0.5.1 候选第二轮）

3. **全量卸载四包在健康检查处误判失败**
   - 现象：清空全部扩展（卸载 foundation/a5CLI/photo-enhance/devtools-ui）时，相机重启后报 `health timeout: front GUI did not reach a mounted page after restart`；实际相机正常、四包未丢，但操作被判失败。
   - 原因：清空后为“无扩展”stock 态，前屏 GUI 的 mounted page 要等 start_target 之后更晚的显示就绪阶段才出现（真机日志显示远超 15s 健康窗口）；`wait_health()` 却在这一阶段强制要求 GUI_PAGE，于是超时。
   - 修复：`foundation/host/camera_lifecycle.py` 在空包（stock）路径只以核心服务/SDK 为提交门，不再因前屏 GUI 页面晚到而失败；有扩展时仍保留原有严格 GUI 健康检查。
4. **macOS 启动前检测宿主其他 ADB 服务并一键结束**
   - 现象：机器上其他应用（其他 Android SDK、旧 adb server）先占用 5037 时，0.5.1 启动相机模式报 `ADB native USB backend is required`；用户通常不知道原因。
   - 修复：新增 `AdbEnvironment.swift` 启动前检查，列出冲突 adb 的路径、`usb_backend`、占用 5037 的 PID 及相关 adb 进程；提供「结束并重启内置 ADB / 继续（可能连接失败）/ 退出」三个按钮。选择结束后自动 kill 冲突 server、用内置 adb 37.0.1 重启并复核 `usb_backend: NATIVE`。
   - 同时修复：启动阶段只有警告弹窗时，关闭弹窗会触发“最后窗口关闭”提前退出；现在只有主窗口关闭才退出。

## 真机验证（2026-12-07 夜）

- 实验机 **A535E1B8**（已 Root、固件 01.06.01.04）用 macOS 0.5.1 真机完成：
  - 云目录检查（GitHub）：PASS（线上仍是 v0.5.0 catalog，0.5.1 未发布）；
  - devtools-ui 卸载 → 重装 → 回滚 → 再重装：全部 committed，六服务 active；
  - **全量卸载四包 → 干净安装四包：PASS**（上述 3 号修复前可复现失败；修复后提交空状态并重新安装成功）；
  - 宿主 ADB 冲突弹窗与「结束并重启内置 ADB」端到端测试通过。
- 证据：`action5/notes/evidence/2026-12-07_051_macos_camera_lifecycle/RESULT.md`。

## 在线能力包目录（GitHub Release）

- 在线检查/下载/导入机制在 0.5.0 已上线，0.5.1 原样继承；本版 Release 将同时携带：
  - `catalog.json` + `catalog.json.sig`（capability/项目 release 身份签名，30 天有效）；
  - `packages/` 下 `photo-enhance 0.4.4`、`devtools-ui 0.4.0` 及 `.sig`；
  - `SHA256SUMS-0.5.1.txt`。
- 默认源 `releases/latest/download/catalog.json`，raw fallback `main/capability-catalog/v1/catalog.json`；包仍走 SHA-256 + Ed25519 双校验，下载只导入、不自动安装。
- 发布资产预览与清单：`release/CLOUD_RELEASE_CHECKLIST_0.5.1_2026-12-07.md`（尚未上传）。

## 构建期防回归（0.5.1 审计后加固）

- `workbench/android/build.sh`：
  - 每次构建**强制重建**共享 `dist/web-dist`（不再沿用可能陈旧的前端缓存）；
  - 版本/日期改为必填（`A5_VERSION`/`A5_RELEASE_DATE`），构建后断言 APK `versionName`/`versionCode` 与源码一致；
  - 已存在同名产物默认拒绝覆盖（`A5_OVERWRITE=1` 才允许）；
  - 新增 Node Ed25519 门禁 `tools/verify-bundled-packages.mjs`（不再依赖 OpenSSL 3 / 不再静默跳过）：校验 `dist build.json.sig`、默认包 release 签名、可选包 release/capability 任一签名、生成后素材的 protocol/SHA-256/optional 签名；无可选包或签名不符即失败。
- `PackageCatalog` 校验 `build.json.protocol==2` 且 foundation/a5CLI 必须齐全；`installSignature()` 改为“包自带的签名优先”，避免旧 profile 导入记录阻断随包 optional 安装。
- 新增 `PackageDefaultsInstallTest`（6 项）：默认包放行、可选包无签名拒绝、非随包无签名拒绝、随包签名优先、旧导入记录不阻断默认包、可选包签名返回。
- 前端版本标识同步为 **0.5.1 技术预览**；共享 `web-dist` 重新生成 `web_dist_sha256=e4e19876eb55e29c01dbdd16bd6015fe9260bbf576945d23cb2e2a853329c5af`。

## 验证

- Android JVM：**245 tests，0 failures / 0 errors**（含新增 6 项）；
- 离线验签矩阵：photo-enhance → capability ✅，devtools-ui → release ✅；
- build.json 中四个随包归档 SHA-256 与实际资产一致；
- APK 签名：v3.2 hybrid（EC P-384 + ML-DSA-65），v2/v3/v3.2 验证通过；证书指纹见上；旧 debug 版需卸载后安装。
- 真机：0.5.1 macOS 已在 A535E1B8 上完成云目录、单包卸载/重装/回滚、全量卸载+干净安装与 ADB 冲突弹窗验证。
- 真机：小米 14 **Android 17（SDK 37）** 已安装 hybrid 签名 0.5.1，并完成云目录、devtools-ui 卸载/安装/回滚、**全量卸载四包与干净安装四包**，全部 committed、final pending=false。证据 `action5/notes/evidence/2026-12-08_android17_hybrid_package_test/RESULT.md`。

## 升级 / 回滚

- 从 0.4.x / 0.5.0（Android Debug 签名）升级：**不能覆盖安装**，需先卸载旧版，再安装 0.5.1；app 私有导入记录会丢失，相机侧已装扩展不受影响。
- 从 0.5.1 起使用 v3.2 hybrid 正式签名；后续 0.5.x 可覆盖升级（同签名身份）。
- 回滚：保留 0.5.0 / 0.4.1 安装包；如 0.5.1 出现异常可卸载新版后装回旧版（app 私有 import 记录会丢失，相机侧包状态不变）。相机侧扩展可用工作台的卸载/回退操作恢复到旧版本。
- 真机验证范围：macOS 在 A535E1B8 完成扩展包生命周期；Android 17（小米 14）完成安装、云目录、全量卸载/干净安装；未覆盖所有 Android 版本与全部拍摄模式。

## 已知边界（发布前请读）

> **发布决策（2026-12-08）**：保留 APK 内 Firehose loader；macOS 保持 ad-hoc 签名，暂不做 Developer ID/公证。两项均按现状发布，后续如需改变再重打产物。

- **Firehose loader**：APK 含 Qualcomm 签名材料 `RedMagicCommon_8Gen2_devprg`，用于 9008/EDL；该材料再分发许可由发布方承担。若用于公开分发，请确认你有权再分发，或从公开 APK 移除 loader（EDL 功能将不可用）。
- **macOS 公证**：DMG 为 ad-hoc 签名、未 notarize（spctl rejected 属预期）；用户首次打开需右键“打开”或按 README 处理 Gatekeeper。若希望普通用户双击无警告，需要 Apple Developer ID + notarization。
- a5CLI 仍为 0.4.0（release 私钥不在本机，见 0.5.0 记录）。
- 0.4.1 线上 APK 仍有上述两个问题；是否下架/标注由发布侧决定。
