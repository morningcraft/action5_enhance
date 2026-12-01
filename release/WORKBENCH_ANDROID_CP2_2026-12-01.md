# Action 5 工作台 Android 壳与 USB 设备状态（2026-12-01）

日期：2026-12-01  
分支：`feat/workbench-root-flow-20261201`  
范围：Android APK 壳（WebView + 本地 loopback HTTP + USB Host 枚举），对应跨平台实施计划里的
“Android 壳 + USB Host”工作包。  
本回合结论：**本地离线构建与 JVM 验证完成；真机安装与设备侧验证由 lead 执行。本回合没有连接手机、
没有安装 APK、没有操作相机、没有写任何分区。**

## 1. 目标与边界

- 页面使用与 macOS 完全同一套共享前端（`dist/web-dist`，hash `1cdbb474…`），不维护 Android 专用前端分支。
- App 只做本地壳：Activity + WebView + 一个监听 `127.0.0.1` 随机端口的 HTTP 服务。
- USB Host 只做**只读枚举和权限申请**：识别 DJI 普通 USB、9008/EDL、900E 三种身份，并展示在页面。
- 不需要手机 Root；不申请存储权限；不写相机、不改手机设置。
- 本构建不提供 ADB、EDL 读写、能力包导入/安装、native 扩展（与 `workbench/contract.json` 的
  `platforms.android` 一致，全部为 false）。

## 2. 构建环境与命令

工具链全部使用本机已有路径，不下载 SDK/JDK：

| 项 | 值 |
|---|---|
| JDK | `/Users/raven/tools/jdk-21.0.12.1+1/Contents/Home`（Temurin 21.0.12.1） |
| Android SDK | `/Users/raven/dev/FG2508WB-connect/research/private/tools/runtime/android-sdk`（platforms/android-36，build-tools/35.0.0，platform-tools） |
| Gradle | `/Users/raven/dev/lumix_reverse/vendor/android-toolchain/gradle-8.13/bin/gradle`（8.13） |
| AGP / Kotlin | `com.android.application` 8.13.2 / `org.jetbrains.kotlin.android` 2.2.21 |
| Gradle 缓存 | `/Users/raven/dev/lumix_reverse/vendor/android-toolchain/gradle-user-home`（`build.sh` 默认 `GRADLE_USER_HOME`；含 AGP/Kotlin/JUnit/Gson，可完全离线） |
| compileSdk / buildTools | 36 / `35.0.0` |
| minSdk / targetSdk | 26 / 35 |
| applicationId / versionName | `dev.action5.workbench` / `2026-12-01`（versionCode `20261201`） |

构建命令：

```bash
cd workbench/android
./build.sh                     # 默认离线；先跑 JVM 测试再 assembleDebug
A5_GRADLE_OFFLINE=0 ./build.sh # Gradle 缓存缺依赖时联网解析
A5_SKIP_TESTS=1 ./build.sh     # 只构建，不跑 JVM 测试
```

`build.sh` 的固定步骤：

1. 优先从 `dist/web-dist`（共享前端产物）复制 `index.html` / `app.js` / `style.css`（有 `manifest.json` 一并复制），
   没有 `dist/web-dist` 时回退到 `workbench/web`；复制目标 `app/src/main/assets/web/`（生成物，gitignored）。
2. 写入 `local.properties` 指向上面的 SDK。
3. 运行 `gradle testDebugUnitTest`（29 个 JVM 测试）与 `gradle assembleDebug`。
4. 复制 APK 到 `dist/android/Action5Workbench-2026-12-01-cp2.apk`，打印大小、SHA-256、`aapt` badging、
   APK 内 `assets/web/*` 清单，并断言 package 名、启动 Activity、assets 与 `WORKBENCH_SESSION` 占位符。
5. 校验失败时以非 0 退出码结束。

产物（本次 clean 构建）：

| 项 | 值 |
|---|---|
| APK | `dist/android/Action5Workbench-2026-12-01-cp2.apk` |
| 大小 | 967 613 bytes（945 KiB） |
| SHA-256 | `8fc270547b44e13232047e5f8d6149ee87194cb7a6baa08f551c2181c77629ab` |
| 签名 | Android Debug（`CN=Android Debug`；本工作包不产出发布签名） |
| 构建日志 | `workbench/android/build/`（最新 `gradle-20261201-195419.log`；每次构建生成时间戳日志） |

可复现性：从干净 `app/build` 连续两次构建得到相同 SHA-256；clean 构建后再增量构建也保持同一
SHA-256。`dist/` 在仓库根 `.gitignore` 中，APK 是本地构建产物、不随 git 提交，以本文件记录的
路径/大小/SHA-256 为准。首次构建时 AGP 曾提示一次 “SDK XML version 4” 兼容告警（build-tools 35
读取 platform-36 的 `package.xml`），不影响构建与 badging，后续构建不再出现。

## 3. 工程结构

```text
workbench/android/
  settings.gradle.kts / build.gradle.kts / gradle.properties / .gitignore
  build.sh                     # 构建 + 打包 + badging/assets 自检
  verify-device.sh             # 可选：真机已安装后的 /api 联调自检（不安装、不改手机设置）
  app/build.gradle.kts         # 无 AndroidX；仅测试依赖 JUnit + Gson（不入 APK）
  app/src/main/AndroidManifest.xml
  app/src/main/res/values/{strings,themes}.xml
  app/src/main/res/xml/device_filter.xml
  app/src/main/res/drawable/ic_workbench.xml
  app/src/main/java/dev/action5/workbench/
    MainActivity.kt            # WebView、USB 接收器、JS 对话框、文件选择、屏幕常亮、退出
    WorkbenchServer.kt         # loopback HTTP 后端（纯 JDK ServerSocket + 线程池）
    WorkbenchContract.kt       # 与 contract.json 对齐的 capability/route 表（纯 Kotlin）
    UsbClassifier.kt           # 纯 Kotlin USB 分类规则 + 快照类型
    UsbMonitor.kt              # Android USB Host 适配（枚举、权限、快照）
    Json.kt                    # 零依赖 JSON 写出/校验（避免依赖 Android org.json 桩）
    WorkbenchBuild.kt          # 版本与 build label
  app/src/test/java/dev/action5/workbench/
    UsbClassifierTest.kt       # 9 个分类规则测试
    WorkbenchContractTest.kt   # 4 个 contract.json 漂移测试
    JsonTest.kt                # 5 个 JSON 写出/解析测试
    WorkbenchServerTest.kt     # 11 个真实 loopback HTTP 端到端测试
```

## 4. 运行形态

1. `MainActivity.onCreate` 加 `FLAG_KEEP_SCREEN_ON`，创建 `UsbMonitor`，注册 USB 广播接收器。
2. `WorkbenchServer.start()` 绑定 `127.0.0.1:0`（随机端口），从 APK `assets/web/` 读取共享前端；
   每次启动生成 24 字节随机 session token（48 位 hex），注入 `index.html` 的
   `<meta name="a5-session">` 与 build label。
3. WebView 打开 `http://127.0.0.1:<port>/`；页面所有 `/api/*` 请求带 `x-a5-session` 头。
4. USB attach/detach/permission 广播与页面轮询都会触发 `UsbMonitor.refresh()`，更新共享快照。
5. `POST /api/shutdown` 返回回执后延迟 200 ms 停止服务并 `finishAffinity()`。

当前没有前台服务：HTTP 服务与 Activity 同生命周期。由于页面需要用户在场查看 USB 状态，本工作包先
依赖屏幕常亮；后续实现 EDL 长任务前需要补前台服务，避免切后台后服务被回收。

WebView 配置：JS + DOM storage 打开；禁止 file/content 访问；禁止 file URL 与多窗口；混合内容禁止；
只允许导航到 `http://127.0.0.1:<本次端口>`，其它地址拦截提示。实现了 `onJsAlert/onJsConfirm/onJsPrompt`
（共享页面用 `window.confirm` 做退出/诊断确认，缺省会静默失跳）和基础 `onShowFileChooser`（SAF，
供后续导入流程用）。

明文 HTTP 只用于 loopback：Manifest 里 `android:usesCleartextTraffic="true"`，服务只绑定 `127.0.0.1`，
不监听局域网。

## 5. 本地 HTTP 后端与 API

安全与行为：

- 只接受 `Host: 127.0.0.1:<本次端口>`；带 `Origin` 时必须等于 `http://127.0.0.1:<本次端口>`，否则
  `403 invalid_loopback`。
- 所有 `/api/*` 校验 `x-a5-session`（`MessageDigest.isEqual` 常量时间比较），失败返回
  `403 {"error":"Invalid Workbench session","code":"invalid_session","contract_version":1}`。
  错误串与 macOS 后端一致，共享前端的 403 自动刷新会话逻辑可复用。
- 请求体上限 1 MB；只支持 HTTP/1.1、`Connection: close`；响应统一带
  `Cache-Control: no-store`、`X-Content-Type-Options: nosniff`、`Referrer-Policy: no-referrer`、
  `Content-Security-Policy: default-src 'self'; base-uri 'none'; frame-ancestors 'none'`。
- 未注册路由返回 `404 route_unavailable`；已注册但本平台没有能力的路由返回
  `404 capability_unavailable`（并带 `missing_capabilities`）。

路由与行为：

| 方法 / 路径 | 需要 capability | Android 端行为 |
|---|---|---|
| `GET /` `/index.html` `/app.js` `/style.css` | —（静态） | 从 APK `assets/web/` 提供，正确 Content-Type；`/` 注入 token/label |
| `GET /api/capabilities` | — | 返回 `contract_version:1`、`platform:"android"`、`app_version`、13 项 capability、`web_dist_sha256` |
| `GET /api/state` | — | `mode:"android"`，空 installed/available，`pending:false`，`native.supported:false` |
| `GET /api/prepare` | — | USB 快照 + `state.phase/serial` + 材料/依赖占位；**不含** `restore_pending`/`boot_session`/`boot_verification` |
| `GET /api/prepare/usb-state` | — | `{"usb_state":{state,message,authorization_hint}}` |
| `POST /api/diagnostics` | diagnosticsExport | 校验 JSON 对象（≤1 MB），写入 `getExternalFilesDir(null)/diagnostics/action5-workbench-diagnostics-<UTC时间戳>.json` |
| `POST /api/shutdown` | shutdown | `{"ok":true,"message":"工作台已退出。"}`，然后关闭服务并退出 Activity |
| `POST /api/prepare/{identify,unlock,verify-boot,repair,restore,reset,route}` | edl | `404 capability_unavailable`，`missing_capabilities:["edl"]` |
| `POST /api/{plan,apply,engineering,recover}` | packageInstall | `404 capability_unavailable` |
| `POST /api/{import,import-bundled}` | packageImport | `404 capability_unavailable` |
| `POST /api/native-log` | nativeExtension | `404 capability_unavailable` |

`GET /api/capabilities` 的 13 项 capability 与 `workbench/contract.json` 的 `platforms.android` 完全一致：
`flash/edl/adb/packageImport/packageInstall/nativeExtension=false`；
`shutdown/fileImport/diagnosticsExport/screenAlwaysOn/usbPermissionPrompt=true`；
`download/clipboard=false`。JVM 测试会解析 `contract.json` 做漂移校验。

`GET /api/prepare` 示例（9008 已连接、已授权）：

```json
{
  "contract_version": 1,
  "inventory": {
    "mode": "android",
    "usb": [{"vid": 1478, "pid": 36872, "product": "QUSB_BULK…", "serial": "0799FF23"}],
    "edl": []
  },
  "state": {"phase": "edl", "serial": "0799FF23"},
  "usb_state": {"state": "edl-9008", "message": "9008/EDL 已连接；Android 端的 EDL 读取与写入能力尚未实现。", "authorization_hint": ""},
  "materials": {"ready": false, "ready_for_default": false, "ready_for_full": false},
  "dependencies": {"pyusb": false, "edlclient": false, "adb": false},
  "restore": {"available": false},
  "routes": [],
  "route_change_allowed": false,
  "data_guard": {"status": "unknown", "message": "Android 端尚未实现 ADB，扩展包状态不可读取"},
  "extensions_installed": null
}
```

`inventory.mode` 固定为 `android`（不是 `edl`），且材料/依赖/恢复都不是 ready，所以共享页面的
解锁/恢复/安装按钮在 Android 上保持禁用；页面不会因为 `restore_pending`/`boot_session` 误判
“恢复已写入、等待相机启动”。

## 6. USB Host 分类与权限

分类规则（`UsbClassifier`，纯 Kotlin、可单测）：

| VID / PID | `usb_state.state` | `state.phase` | 目标设备 | 说明 |
|---|---|---|---|---|
| `0x2CA3 / 0x0025` | `dji-normal-no-adb` | `ordinary` | 是 | DJI Action 5 Pro 普通 USB（私有接口，无 ADB） |
| `0x05C6 / 0x9008` | `edl-9008` | `edl` | 是 | Qualcomm EDL / 9008；`serial` 取 `device.serialName ?: device.deviceName` |
| `0x05C6 / 0x900E` | `qdl-900e` | `edl` | 是 | 900E 中间态，提示重新进入 9008 |
| 其它 VID/PID | `usb-other` | `absent` | 否 | 其它 USB 设备，不请求权限 |
| 无目标设备 | `absent` | `absent` | — | 未连接 |

- 多台目标设备（普通 USB/9008/900E 合计 ≥2）：`state.phase = "multiple"`，`state.serial` 为空，
  `usb_state.message` 提示只保留一台；页面 `inventory.mode` 仍为 `android`，不会误启用写入按钮。
- 有目标设备但 `UsbManager.hasPermission` 为 false：`usb_state.message` 与 `authorization_hint`
  同时为“请在系统弹窗允许访问 USB 设备”。
- 权限申请：对每台目标设备调用 `UsbManager.requestPermission(device, PendingIntent)`；按 `deviceId`
  去重（同一设备只弹一次，避免页面 5 秒轮询反复弹窗），设备拔出后清除记录，重新插入可再申请。
- PendingIntent 组合：显式 Intent（`setPackage`）+ Android 12+ 使用 `FLAG_MUTABLE`。原因：USB 权限结果
  由系统把 `EXTRA_DEVICE`/`EXTRA_PERMISSION_GRANTED` 填进结果 Intent；Android 14+ 只禁止“隐式 +
  MUTABLE”，隐式 Intent 已消除。权限结果广播触发一次状态刷新，轮询也会在 5 秒内反映授权结果。
- 串口读取兼容：本机固定的 android-36 stub 里没有 `UsbDevice.getSerialName()`（API 29+），
  因此使用仍可调用的 legacy `getSerialNumber()`（API 29 起标记 deprecated；读串口需权限，
  异常时回退空串并展示 `deviceName`）。
- Manifest：`uses-feature android.hardware.usb.host required=true`；主 Activity 增加
  `USB_DEVICE_ATTACHED` intent-filter + `res/xml/device_filter.xml`（2ca3:0025、05c6:9008、05c6:900e），
  插入已知设备时可直接拉起工作台；`INTERNET` 权限仅用于 loopback socket。

## 7. 与共享前端的集成

- APK 内 `assets/web/` 来自 `dist/web-dist`：`index.html` SHA-256 `cfaeac3d…`、`app.js` `f3c6c72c…`、
  `style.css` `2a5e8374…`，与 `dist/web-dist/manifest.json` 的 `web_dist_sha256`
  `1cdbb47415a2f99d40d93bfcc7207988477a8a69d101f3b5e0b25996b50cc836` 对应；后端在
  `/api/capabilities` 里回传该 hash。
- 前端启动先 `GET /api/capabilities`，按 capability 隐藏 EDL/安装/导入相关按钮，并显示平台提示
  “当前平台版本只提供设备连接状态；9008/EDL 刷机与扩展包安装尚未开放。”。
- 页面可用状态：普通 USB 已连接 / 9008 已连接 / 900e 中间态 / 检测到多台设备 / 等待连接；
  未授权时显示系统权限提示。
- 诊断按钮在 `download=false` 时走 `POST /api/diagnostics`，文件落在 App 专属外部目录；退出按钮
  `POST /api/shutdown` 后应用退出。

## 8. 验证记录

已执行（全部在本机，未连接手机）：

1. **离线 clean 构建通过**：删除 `app/build`、`.gradle` 后 `./build.sh` 退出码 0；
   `testDebugUnitTest` 与 `assembleDebug` 均 `BUILD SUCCESSFUL`。
2. **JVM 测试 29 个全部通过**（0 skipped / 0 failures / 0 errors）：
   - `UsbClassifierTest` 9：三种身份、其他设备、absent/multiple、serial 回退、未授权提示；
   - `WorkbenchContractTest` 4：`contract.json` 版本、android capability 表、路由表/requires 一致、
     写入能力全关闭；
   - `JsonTest` 5：渲染顺序、字符串转义往返、嵌套值往返、非法 JSON 拒绝；
   - `WorkbenchServerTest` 11：真实 loopback 服务端到端（静态文件 + token 注入、capabilities 13 项、
     state、prepare 各 phase、usb-state、403 invalid_session、404 route_unavailable、
     404 capability_unavailable、非 loopback Host 拒绝、1 MB 上限、diagnostics 落盘、
     shutdown 回执 + 回调）。测试用假 USB 快照源，不需要手机/相机。
3. **`aapt` badging**：
   `package: name='dev.action5.workbench' versionCode='20261201' versionName='2026-12-01'`；
   `sdkVersion:'26'`、`targetSdkVersion:'35'`；`application-label:'Action 5 工作台'`；
   `launchable-activity: name='dev.action5.workbench.MainActivity'`；
   `uses-permission: android.permission.INTERNET`；`uses-feature: android.hardware.usb.host`；
   `application-debuggable`。
4. **APK 内容**：`assets/web/{index.html,app.js,style.css,manifest.json}` 存在且与 `dist/web-dist`
   哈希一致；`res/xml/device_filter.xml` 已编译进 `resources.arsc`；Manifest 中
   `USB_DEVICE_ATTACHED` intent-filter 与 device_filter meta-data 可用 `aapt dump xmltree` 读到；
   应用类位于 `classes3.dex`（MainActivity/WorkbenchServer/UsbMonitor/…），`classes3.dex` 中无
   Gson/测试类残留。
5. **签名**：`apksigner verify --print-certs` 通过，证书 `CN=Android Debug`（仅调试安装用）。
6. **可复现性**：clean 构建两次、clean 后增量构建一次，APK SHA-256 都是 `8fc27054…`。
7. `verify-device.sh` 通过 `bash -n` 语法检查，但**未对真机执行**（本回合不安装 APK）。

未验证（需要真机，由 lead 安装后执行）：

- APK 安装与冷启动、WebView 实际渲染、`window.confirm` 弹窗、页面 capability 提示；
- 真实 USB 枚举：普通 USB / 9008 / 900E / 多台设备；系统 USB 权限弹窗与授权后 5 秒内状态更新；
- 相机插拔时 Activity 自动拉起（USB_DEVICE_ATTACHED intent-filter）；
- `POST /api/diagnostics` 在真机上的落盘路径与文件可读性；
- `POST /api/shutdown` 后应用完全退出；
- 横竖屏/分屏（Activity 声明 configChanges，不会重建服务）、切后台/进程被杀后的表现；
- 9008 深刷线连接下的稳定性（本构建不做任何 USB 数据传输）。

## 9. 已知限制与后续

- **能力边界**：不提供 ADB、EDL 读写、分区备份/写入、包导入/安装/回退、native 扩展；这些路由在
  Android 上返回 `404 capability_unavailable`，页面按 capability 隐藏对应按钮。
- **前台服务未实现**：HTTP 服务与 Activity 同生命周期；保持界面在前台 + 屏幕常亮。后续 EDL
  长任务工作包前需要补最小前台服务（通知 + `startForeground`），否则切后台可能被系统回收。
- **分区存储**：Android 10+ 下诊断文件写 App 专属外部目录
  （`Android/data/dev.action5.workbench/files/diagnostics/`），不需要存储权限；能力包导入、
  诊断分享/导出到用户可访问目录需要 SAF，留给后续导入/包管理工作包。
- **文件选择器**：已实现基础 `onShowFileChooser`（SAF），但本构建 `packageImport=false`，
  导入流程未接通。
- **USB 权限拒绝**：同一设备一次拒绝后不再自动弹窗，需要重新插拔设备或重启应用再授权。
- **serial 读取**：`getSerialName()` 在本机 stub SDK 中缺失，改用 legacy `getSerialNumber()`；
  真机上若未授权或系统隐藏 serial，页面展示 `deviceName` 回退。
- **签名**：仅 debug 签名；发布签名与 APK 分发策略不在本工作包内。
- **机型兼容**：未在 Xiaomi 14（Android 15）或其它 OTG 机型上验证 USB Host 供电/枚举稳定性；
  需要 lead 按第 10 节做一次真机检查。

## 10. 真机安装与验证（交给 lead）

本回合**不执行**下列安装/测试命令，仅作为交接。写文档时的只读检查显示
`adb devices` 里 Xiaomi 14 `3e273ad6` 处于 `device` 状态（本回合没有安装、没有执行任何设备命令修改）；
是否仍在线以 lead 安装前重新检查为准。

```bash
export ANDROID_HOME=/Users/raven/dev/FG2508WB-connect/research/private/tools/runtime/android-sdk
ADB="$ANDROID_HOME/platform-tools/adb"

# 1. 安装（由 lead 确认设备后执行；不要清数据）
"$ADB" -s 3e273ad6 install -r dist/android/Action5Workbench-2026-12-01-cp2.apk

# 2. 启动并拿本次 loopback 端口
"$ADB" -s 3e273ad6 shell am start -n dev.action5.workbench/.MainActivity
"$ADB" -s 3e273ad6 logcat -d -s Action5Workbench:I | grep A5_WORKBENCH_URL

# 3. 可选：脚本化校验 /api 合约（不安装、不改设置、不写相机；会重启 App 并 POST 一次诊断）
workbench/android/verify-device.sh 3e273ad6

# 4. 卸载（如需要）
"$ADB" -s 3e273ad6 uninstall dev.action5.workbench
```

`verify-device.sh` 做的事：重启 App → 从 logcat 读端口 → `adb forward` → 用页面里的 48 位
session token 请求 `/api/capabilities`、`/api/state`、`/api/prepare`、`/api/prepare/usb-state`，
校验 contract v1 形状、错误码（错误 token/未知路由/能力缺失）、诊断落盘；不调用 `/api/shutdown`。
注意脚本会 `pm path` 检查是否已安装，**不会自己安装 APK**。

手工检查点：

1. 不接相机：页面显示“等待相机连接”，无红色 API 错误；
2. 相机普通 USB 接入：显示“普通 USB 已连接”，提示 USB 权限则点允许后消失；
3. 9008（深刷线/按电池流程）：显示“9008/EDL 已连接”，但所有写入/解锁按钮不可用，
   页面顶部有“只提供设备连接状态”的平台提示；
4. 同时接两台目标设备：显示多台设备提示；
5. 诊断按钮 → 页面提示保存路径；退出按钮 → 应用退出。

## 11. 文件清单

| 路径 | 说明 |
|---|---|
| `workbench/android/build.sh` | 构建/打包/自检（离线默认） |
| `workbench/android/verify-device.sh` | 真机已安装后的 /api 联调自检（本回合未执行） |
| `workbench/android/settings.gradle.kts`、`build.gradle.kts`、`gradle.properties` | Gradle 工程（AGP 8.13.2 / Kotlin 2.2.21） |
| `workbench/android/app/build.gradle.kts` | Android 应用配置；无 AndroidX；测试依赖 JUnit/Gson |
| `workbench/android/app/src/main/AndroidManifest.xml` | USB host feature、ATTACHED filter、Internet、明文 loopback |
| `workbench/android/app/src/main/java/dev/action5/workbench/MainActivity.kt` | WebView/JS 对话框/文件选择/USB 接收器/常亮/退出 |
| `workbench/android/app/src/main/java/dev/action5/workbench/WorkbenchServer.kt` | loopback HTTP 后端与 `/api` 合约 |
| `workbench/android/app/src/main/java/dev/action5/workbench/WorkbenchContract.kt` | contract v1 的 capability/route 表 |
| `workbench/android/app/src/main/java/dev/action5/workbench/UsbClassifier.kt`、`UsbMonitor.kt` | USB 分类规则与 Android USB Host 适配 |
| `workbench/android/app/src/main/java/dev/action5/workbench/Json.kt` | 零依赖 JSON 写出/校验 |
| `workbench/android/app/src/main/res/**` | 主题、字符串、图标、`device_filter.xml` |
| `workbench/android/app/src/test/java/dev/action5/workbench/*.kt` | 29 个 JVM 测试（分类/合约/JSON/HTTP 端到端） |
| `dist/android/Action5Workbench-2026-12-01-cp2.apk` | 构建产物（gitignored）：937 120 bytes，SHA-256 `8fc27054…` |

## 2026-12-01 20:35 真机安装与联调更新

本节记录文档主体完成后的 lead 真机动作与结果；上一节“未安装 APK”状态已被本节取代。

- 设备：Xiaomi 14（`houji`，adb serial `3e273ad6`），未 root。
- 安装：`adb install -r --user 0 dist/android/Action5Workbench-2026-12-01-cp2.apk` 成功；首次直接 `adb install` 返回 `INSTALL_FAILED_USER_RESTRICTED: Install canceled by user`，加 `--user 0` 并在手机上确认后成功。安装确认弹窗需要用户在手机上点一下。
- 启动：`adb shell am start -n dev.action5.workbench/.MainActivity` 成功；logcat `Action5Workbench:I` 输出 `A5_WORKBENCH_URL=http://127.0.0.1:<port>/`。
- 联调：`adb forward tcp:<port> tcp:<port>` 后读取页面 token，`GET /api/capabilities` 返回 `contract_version:1`、`platform:"android"`、13 项 capability 与 `contract.json.android` 一致、`web_dist_sha256=1cdbb474…`；`GET /api/prepare` 返回 `phase:"absent"`、`usb:[]`、`data_guard.status:"unknown"`，无 `restore_pending/boot_session`；`GET /api/state` 返回 `mode:"android"` 空包状态。
- 页面：WebView 正常渲染共享前端；有限能力下隐藏 hero、刷机/恢复动作与扩展包入口，显示“Android 技术预览 / 设备状态”和能力说明，顶部为“等待设备 / 等待相机连接”，无横向溢出（1200×2670 截图核对）。
- 屏幕常亮：Activity `FLAG_KEEP_SCREEN_ON` 已生效，未锁屏。
- **尚未验证**：Action 5 Pro 通过 USB-C 接到手机后的 USB Host 枚举、系统 USB 权限弹窗、普通 USB / 9008 / 900E 状态切换、`USB_DEVICE_ATTACHED` 自动拉起、诊断落盘实际路径与 `shutdown` 退出。原因是当前环境只有一根 USB 线连接手机与 Mac 做 ADB，无法同时把相机接到手机；用户计划回家后用无线 ADB 连接手机，再实测相机 USB Host 与 CP3 EDL。
- 当前 APK：`dist/android/Action5Workbench-2026-12-01-cp2.apk`，967 613 bytes，SHA-256 `8fc270547b44e13232047e5f8d6149ee87194cb7a6baa08f551c2181c77629ab`，Android Debug 签名（非发布签名）。

## 2026-12-02 00:56 无线 ADB + 相机 USB 真机验收

用户回家后开启 Xiaomi 14 无线调试。配对与连接：

```bash
adb mdns services   # 发现 _adb-tls-pairing._tcp 192.168.31.76:45345
adb pair 192.168.31.76:45345 <六位配对码>
adb connect 192.168.31.76:34041
```

结果：`adb devices -l` 显示 `192.168.31.76:34041 device product:houji model:23127PN0CC`；后续安装、启动、logcat、`adb forward` 全部通过 Wi-Fi 完成。

### 普通 USB

相机用 USB-C 接到手机并授权后，`GET /api/prepare` 返回：

```json
{"inventory":{"mode":"android","usb":[{"vid":11427,"pid":37,"product":"OsmoAction5pro_SN:0799FF23","serial":"123456789ABCDEF"}],"edl":[]},
 "state":{"phase":"ordinary","serial":""},
 "usb_state":{"state":"dji-normal-no-adb","message":"","authorization_hint":""}}
```

即 VID 0x2CA3 / PID 0x0025、普通 USB、无 ADB，符合 Android 端“只读状态”的预期。logcat 确认 `USB_DEVICE_ATTACHED` 广播触发了 `dev.action5.workbench/.MainActivity` 自动拉起。页面显示“普通 USB 已连接 / 相机已连接（普通 USB） / USB 状态：DJI 普通 USB（只读状态）”。

### 9008/EDL

用户用深刷线把相机切到 9008 后，`GET /api/prepare` 返回：

```json
{"inventory":{"mode":"android","usb":[{"vid":1478,"pid":36872,"product":"QUSB_BULK_CID:0437_SN:0799FF23","serial":"/dev/bus/usb/001/002"}],"edl":[]},
 "state":{"phase":"edl","serial":"/dev/bus/usb/001/002"},
 "usb_state":{"state":"edl-9008","message":"9008/EDL 已连接；Android 端的 EDL 读取与写入能力尚未实现。"}}
```

即 VID 0x05C6 / PID 0x9008，Android USB Host 能枚举并显示“9008/EDL 已连接”。页面明确只读、不会写入相机。

### 用户反馈的时序差异

用户观察到：从按住深刷线按钮接上 Action 开始，PC 端约 3–5 秒出现 9008，而手机端约需 30 秒才显示“EDL 已连接”。因此 Android 页面的引导已改为：**进入 9008 时按住深刷线按钮，直到本页显示“9008/EDL 已连接”再松开**，并在能力说明里注明手机端通常比电脑慢。CP3 的只读读取流程也应沿用这条引导。

### 仍未验证

- 900E/QDL 中间态。
- 诊断文件在真机的实际保存路径与 `shutdown` 退出。
- 横竖屏/切后台/进程被杀后的 USB 重连（后续补）。
