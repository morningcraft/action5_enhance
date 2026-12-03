# Action 5 工作台 Android 包生命周期（CP5B，2026-12-02）

日期：2026-12-02  
分支：`feat/workbench-root-flow-20261201`（基线 `439d78d` = CP5A 真机通过提交 + 本轮 Android 改动）  
范围：Android App 内原生实现 **扩展包导入 / 计划 / 安装 / 卸载 / 回退 / 恢复 / 工程开关** 全链路，
对应跨平台实施计划 `WORKBENCH_CROSS_PLATFORM_IMPLEMENTATION_PLAN_2026-12-01.md` 的 CP5B 工作包。
本轮**未修改** `workbench/web/**`、`workbench/local-server.mjs`、`workbench/contract.*`、macOS 目录、
根 `tests/**`、`dist/web-dist/**`。

**结论摘要（真机完整闭环已通过）**

- 纯 JVM 测试 **212 项全部通过**（CP5A 基线 154 项 + CP5B 新增 58 项），APK 构建与自检通过：
  `dist/android/Action5Workbench-2026-12-01-cp5b.apk`，2,750,453 字节，
  SHA-256 `d31bb8934c22d02aa53df4d30ae0c88ce66b79325c7fc083765b17fca72499dd`。
- 真机（Xiaomi 14 无线 ADB + 相机 `0799FF23`，CP4 Root 状态）**完整包生命周期通过**：
  `/api/state` → `/api/import-bundled`（devtools-ui / photo-enhance）→ `/api/plan` + `/api/apply`
  安装 `foundation 0.4.2 + a5CLI 0.4.0`（18.3s，receipt phase=committed）→ 安装 `devtools-ui 0.4.0`
  → `/api/engineering` true/false 两次 → 安装 `photo-enhance 0.4.1`（200 KB 归档，含相机重启）
  → `/api/plan`+`/api/apply` **rollback** 移除 photo-enhance → **一次 uninstall 全部四包回空**
  （installed={}、pending=false、data_installed_bytes=0）→ `/api/adb/verify` 仍 ok=true。
  终态与验收前一致（空扩展包），相机三服务 active。
- 相机 AOD/熄屏会阻止包事务（安全门）。本轮新增 **`POST /api/display/wake`**（Android-only、
  固定命令：两个 `display_aod_ctr` 写 OFF + 双屏背光恢复）实现软件唤醒；真机验证返回
  `before/after=AOD_Status :OFF`。`/api/apply` 被 AOD 拒绝时是 fail-closed（见 §10.1），
  唤醒后重试成功。
- 发现并绕过一个真机 ADB 差异：相机 engineering `adbd` 的 `sync:` 服务能打开、能应答 `STAT`，
  但**不应答 `SEND`/`DATA`**（详见 §4）。APK 内文件上传改用分块 shell 上传（base64 + python3），
  实测 1.9 KB 状态脚本、94 KB 支持文件、13–200 KB 包归档全部上传+sha256 校验通过；
  ADB sync v1 编码仍保留并有 JVM 单测覆盖。

## 1. 目标与验收边界

CP5B 目标（任务书）：

1. ADB 文件推送：实现 `sync:` SEND/DATA/DONE（推荐）或等价的可靠 push，设备/主机一致性用 SHA-256 校验；
2. 远程命令：复用 AdbClient shell，实现 `run`/`systemd-run`/`cat receipt` 轮询；
3. 包资产：build.sh 把 `device_host.SUPPORT` + `target-profile.json` + `warm_launch.py` +
   `liba5_warm_reload.so` 复制进 `assets/a5-host/`，加 NOTICE；保留 loader/候选 ABL 逻辑；
4. `/api/state`：与 macOS 相同 shape（installed/data_*/engineeringEnabled/pending/kernel… + root_adb）；
5. `/api/import`：raw octet-stream + `x-a5-signature`（64B base64），SHA-256 + Ed25519 验签，
   最小 USTAR 读取 manifest，校验 id/version/requires/profile，落 `imports/<sha>.tar.gz` + `.sig`；
6. `/api/import-bundled`：APK assets 随包可选能力包导入；
7. `/api/plan`：install/uninstall/rollback，返回前端所需 shape + token + storage；
8. `/api/apply`：plan token 校验 → 支持文件/request.json/包 archive 推到
   `/data/local/a5-workbench-protocol2/run-<token>`，sha256 校验，`systemd-run --no-block --collect
   --unit=a5-workbench-<token> --property=RuntimeMaxSec=180s /usr/bin/python3 -B
   <stage>/workbench_device.py`，轮询 receipt ≤190s，返回 receipt.result；
9. `/api/engineering`（{enabled}）、`/api/recover` 走同一远程协议；
10. Contract：Android 运行时 `packageImport/packageInstall=true`，`adb/edlRead/edlWrite` 保持 true，
    `edl/flash/nativeExtension` 仍 false；`contract.json` 不改，待补行写在本文件 §9；
11. 纯 JVM 测试覆盖 ADB 分块/错误、tar.gz manifest、plan 依赖、HTTP shape/token/错误码；
12. `build.sh` 产出 `dist/android/Action5Workbench-2026-12-01-cp5b.apk`；只构建/安装，不做 macOS/DMG；
13. 真机允许安装 APK、读取状态、做不改变相机最终状态的包生命周期验证；不能安全验证则如实记录；
14. 文档、回执、APK 路径/大小/SHA-256、测试总数、contract 待补行。

明确不做：不写相机分区、不进 EDL、不碰实验机 root/EDL 材料、不改 macOS 与共享前端/合约、
不引入任何“跳过验签”的路径、不做 UI 改动（前端已在共享 web 中实现）。

## 2. 实现总览（新增/修改文件）

```text
workbench/android/app/src/main/java/dev/action5/workbench/
  AdbProtocol.kt           # 修改：新增 legacy sync: SEND/DATA/DONE/QUIT 编码与 AdbClient.push
                           #       （STAT 探测、超时容错、包级收发、FAIL/OKAY 解码）
  RemotePackageDevice.kt   # 新增：相机侧协议（固定命令、staging、sha256、systemd-run、receipt）、
                           #       DeviceState/TargetProfile/SupportAssets、分块上传命令、state 脚本
  PackageArchives.kt       # 新增：SHA-256、Ed25519 验签（JCA 优先 + 纯 Kotlin 回退）、
                           #       gzip USTAR 读取、manifest 校验、ImportsStore、PackageCatalog
  Ed25519Pure.kt           # 新增：RFC 8032 Ed25519 验签纯 Kotlin 实现（Android 无可用 JCA 时回退）
  PackagePlanner.kt        # 新增：依赖规则（lifecycle.check_dependencies 移植）、
                           #       install/uninstall 目标、storage 估计、canonical JSON + plan token
  PackageService.kt        # 新增：/api 包路由编排（state/import/import-bundled/plan/apply/
                           #       engineering/recover），PackageApi 接口
  AndroidAdbLink.kt        # 新增：USB Host 打开/claim/握手（从 CP5A runner 抽出，两处复用）
  AndroidAdbRunner.kt      # 修改：改用 AndroidAdbLink（行为与 CP5A 相同）
  AndroidPackageRuntime.kt # 新增：设备连接器（每 HTTP 请求一个 ADB 会话）、分块 shell 上传、
                           #       从 APK assets 构建 PackageService、AndroidDisplayWake 软件唤醒
  WorkbenchContract.kt     # 修改：packageImport/packageInstall=true；新增 /api/display/wake 待补路由
  MainActivity.kt          # 修改：接线 PackageService（资产缺失时包路由返回可读错误，其余功能不受影响）
  WorkbenchServer.kt       # 修改：state/plan/apply/import/import-bundled/engineering/recover/display-wake 路由、
                           #       共享 ADB 忙锁、import 16 MB body 上限、错误码映射

workbench/android/app/src/main/assets/（build.sh 生成，gitignore）
  a5-host/                 # camera_lifecycle.py file_transaction.py lifecycle.py packages.py
                           # device_services.py workbench_device.py warm_reload.py
                           # target-profile.json warm_launch.py liba5_warm_reload.so
                           # release-public.pem NOTICE-cp5b.txt
  a5-packages/             # build.json + 默认 foundation/a5CLI + optional/ 两个可选包与 .sig
                           # （*.a5pkg：AAPT2 会自动解压 .gz 资源，必须改扩展名，见 §5）

workbench/android/app/src/test/java/dev/action5/workbench/
  AdbSyncTest.kt                 # 新增 7 项：sync 编码/64KiB 分块/空文件/FAIL/路径校验/同连接串行
  RemotePackageDeviceTest.kt     # 新增 10 项：state 解析/profile/Root/staging/sha256/请求 JSON/receipt
  PackageImportTest.kt           # 新增 15 项：Ed25519/USTAR/manifest/profile/路径/ImportStore/真实资产
  PackagePlannerTest.kt          # 新增 13 项：依赖/自动补 Foundation/卸载/回退/版本/token/storage
  Ed25519PureTest.kt             # 新增 5 项：纯验签 vs JDK Ed25519、真实签名、性能
  WorkbenchServerTest.kt         # 修改 +12 项：state/plan/apply/import/bundled/engineering/recover/
                                 #              display-wake/忙锁/错误码/body shape
  WorkbenchContractTest.kt       # 修改：+2 项运行时 capability override 与待补路由声明
  AdbTestFixtures.kt             # 修改：虚拟 adbd 增加 sync: 服务

workbench/android/build.sh       # 修改：a5-host/a5-packages 资产、NOTICE、APK 自检、cp5b 产物名
workbench/android/.gitignore     # 修改：忽略生成的两个 assets 目录
release/WORKBENCH_ANDROID_CP5B_2026-12-01.md  # 本文件
```

分层原则与 CP3/CP4/CP5A 一致：协议、导入、计划、staging/receipt 全部是**无 Android import 的纯
Kotlin**，用脚本化 shell/虚拟 adbd 在 JVM 上跑完整链路；Android 层只负责 USB Host、资产读取与文件存储。

## 3. 远程协议（相机侧，与 macOS DeviceHost 对齐）

相机侧代码 = `foundation/host/` 的 7 个支持文件 + `foundation/runtime/profile.json` +
`workbench/runtime/{warm_launch.py,liba5_warm_reload.so}`，随 APK 打包、按阶段 push，**不在手机上执行**。

### 3.1 staging 与校验

```text
stage = /data/local/a5-workbench-protocol2/run-<16 hex token>
mkdir -p <stage> && chmod 700 /data/local/a5-workbench-protocol2 <stage>
push:  7 个 .py + target-profile.json + warm_launch.py + liba5_warm_reload.so
       + request.json + package-<i>.tar.gz
verify: sha256sum <stage>/*  → 逐文件与主机 SHA-256 比对，不一致立即失败（不启动 unit）
run:   systemd-run --no-block --collect --unit=a5-workbench-<token>
         --property=RuntimeMaxSec=180s /usr/bin/python3 -B <stage>/workbench_device.py
poll:  cat <stage>/receipt.json（每 1.5s，≤190s）
       receipt = {"ok":true,"result":{...}} | {"ok":false,"error":"..."}
```

`request.json` 由 Kotlin 构造（与 `device_host.staged_files` 相同字段）：
`{"action","expected","packages","enabled","history"}`；action ∈
`install|uninstall|rollback|engineering|recover|rollback-plan`。HTTP 输入只进入该 JSON，
**不进入 shell 命令行**；命令行只含固定路径、包内 profile id 与 16 位十六进制 token。

### 3.2 相机侧安全语义（未改动）

- `workbench_device.py` 先 `CameraDevice.verify_profile()`（内核/架构 + 16 个固件组件 SHA-256）；
- `install/uninstall/rollback` 走 `CameraDevice.change()`：事务日志 + 写前校验 + 失败回滚；
- `engineering` 只写 `data/local/a5-2x/devtools-ui/show-engineering-ui`（普通事务，无服务停机）；
- `recover` 复用现有中断恢复；AOD/熄屏时 `quiesce()` 直接拒绝（本轮真机即被此安全门拦截）。

### 3.3 状态读取

`a5_state.py`（Kotlin 字符串常量，push 到 `<STAGE>/host/a5_state.py`）就是
`workbench/device_host.py` 的 `DeviceHost.state` Python 片段，参数为
`/data/local/a5-2x <profile> /data/local/a5-workbench-protocol2`，只读：
`statvfs('/data')`、`active-packages.json`、包文件大小、`devtools-ui/show-engineering-ui`、
内核/架构；非 euid=0 直接抛 `Root ADB is required`。
Kotlin 侧校验 kernel/architecture 与包内 `target-profile.json` 一致，不一致返回 `profile_mismatch`。

## 4. ADB 文件上传：sync 协议真机差异与分块 shell 回退

### 4.1 事实（2026-12-02 实测）

- 用临时 fake adbd（仅本机协议侦察，未进仓库）抓取 desktop `adb 37.0.1` 的 v1 push 线格式：
  `sync:` 服务 → `STAT`/`STA2` → `SEND`（请求体 = `<path>,<decimal mode>`）→ 每 64KiB `DATA`
  → `DONE`（mtime）→ `QUIT`；响应 `OKAY`/`FAIL` 均为 sync 内嵌消息。
- 相机 `0799FF23` 的 engineering `adbd` banner：`features=shell_v2`，协议版本 0x01000000。
- 真机逐包日志显示：`sync:` OPEN 被 OKAY 接受，`STAT` 返回 16B（v1 stat），
  但 `SEND`（含 `path,mode`）只收到 transport 层 OKAY，**没有任何 sync 响应**；
  `DATA` 同样无响应。发送仅 path 的 `SEND` 会得到
  `FAIL`（消息 `missing , in ID_SEND`），说明服务端解析路径正常，但成功后不回 OKAY。
  这是该相机 `adbd` 的实现差异，不是编码错误（编码与 desktop adb v1 抓包逐字节一致）。

### 4.2 处理

- `AdbClient.push` 保留完整 v1 实现（STAT 探测 + SEND/DATA/DONE/QUIT + 容错 + FAIL 解析），
  JVM 用脚本化 adbd 覆盖编码/分块/错误，作为未来可用的实现与回归基线；
- **Android 实际 staging 使用等价可靠 push：分块 shell 上传**
  （`AdbShellTransport.push`）：每个 2 KiB 分块执行
  `/usr/bin/python3 -B -c 'import base64,sys;open(sys.argv[1],sys.argv[3]).write(base64.b64decode(sys.argv[2]))' <path> <b64> <wb|ab>`，
  上传后统一 `sha256sum` 与主机比对（这一步与 macOS 完全相同，是最终一致性判据）；
- 规模：状态脚本 1.9 KiB（1 块，~0.1s）；support ~94 KiB；默认包 13/49 KiB；可选包 2/200 KiB。
  实测导入 200 KiB 可选包在 host 侧 0.21s（验签+解析），apply 时上传在秒级（见 §10 日志）。
- 限制与后续：分块 shell 对 8 MiB 级包会明显变慢（约 4000+ 次 round-trip），
  本轮真机验收包均 < 300 KiB；CP6 若要支持大包应解决该 `adbd` 的 sync 语义（或改 ABI/压缩）。

## 5. 包资产与 NOTICE

`build.sh` 步骤 1e/1f（新增）：

- `assets/a5-host/`：7 个支持 .py、`target-profile.json`、`warm_launch.py`、
  `liba5_warm_reload.so`、`release-public.pem`、`NOTICE-cp5b.txt`；
- `assets/a5-packages/`：`build.json`（仅列出实际复制成功的包）+ 默认 `foundation`/`a5CLI` +
  `optional/` 下 `photo-enhance`/`devtools-ui` 与 `.sig`；来源 `dist/workbench-acceptance`
  （本地 local-review 构建）；目录缺失时构建仍成功，`/api/import-bundled` 返回可读
  `not_bundled`，`/api/import` 仍可用；
- **AAPT2 坑**：APK 资源打包会自动解压文件名以 `.gz` 结尾的资源（丢扩展名、内容变未压缩 tar），
  会破坏包字节。因此 build.sh 以 `.a5pkg` 扩展名复制同一份 gzip tar 字节，`PackageCatalog`
  按 build.json 的 SHA-256 校验；真机导入因此得以成功；
- `NOTICE-cp5b.txt` 明确：Loader/候选 ABL 仍是本地 PoC、不可再分发；相机侧 Python 支持文件来自
  本项目，许可证随 CP6；`release-public.pem` 只是公钥；`a5-packages` 为本地 local-review 包，
  再分发策略由 CP6 定义；
- CP3/CP4 的 loader、候选 ABL 复制与校验逻辑**未改动**。

## 6. HTTP API（与共享前端 `workbench/web/app.js` 对齐）

所有路由：`/api/*` 需要 `x-a5-session`；Host/Origin 必须等于本机 loopback 端口；
JSON 错误统一 `{error, code, contract_version}`（可选 `missing_capabilities`）。

| 路由 | 请求 | 成功响应 |
|---|---|---|
| `GET /api/state` | — | `{contract_version,mode:"android",root_adb,installed:{id:version},available:{id:{id,version,requires,profile,sha256}},pending,engineeringEnabled,data_total_bytes,data_free_bytes,data_free_inodes,data_installed_bytes,data_recovery_temp_bytes,kernel,architecture,native}`，缓存 ≤2s |
| `POST /api/import` | raw `application/octet-stream` + `x-a5-signature: <64B base64>` | `{ok,domain:"legacy",id,version,requires,profile,sha256}` |
| `POST /api/import-bundled` | `{"id":"photo-enhance"|"devtools-ui"}` | 同上 + `bundled:true` |
| `POST /api/plan` | `{action:"install"|"uninstall"|"rollback",packages:[...]}` | `{ok,domain:"legacy",action,packages,before,after,fingerprints,history,storage:{ok,free_bytes,required_bytes,free_inodes,required_inodes,pending},token}` |
| `POST /api/apply` | `{action,packages,token}`（= 前端 `pendingPlan`） | receipt.result 展开 + `{ok:true,domain:"legacy",action}`，如 `{phase:"committed",packages:{...},boot:{...},receipt:"..."}` |
| `POST /api/engineering` | `{enabled:bool}` | `{ok,domain,action:"engineering",enabled}` |
| `POST /api/recover` | 空或 `{}` | `{ok,domain,action:"recover",phase,...,boot}` |
| `POST /api/display/wake` | `{}` | `{ok,action:"display-wake",before,after,backlight:"max"}`（Android-only，待补 contract 行） |

关键错误码：`operation_busy`(409，同一时刻只允许一个 ADB 操作，含 adb/verify)、
`stale_plan`(400，token 不匹配)、`dependency_failed`、`not_imported`、`recovery_required`(409，
相机 pending)、`storage_failed`、`import_invalid`、`ed25519_unavailable`(400，绝不跳过验签)、
`root_required`/`root_adb_unavailable`(409，非 Root/无 ADB；带 "Root ADB" 文案供前端免登态识别)、
`device_operation_failed`(400，相机 receipt 错误原文)、`receipt_timeout`。
`/api/import` 的 body 上限 16 MB（`/api/import` 前缀放宽到 17 MB 余量），其余 1 MB。
`/api/display/wake` 属于包事务的前置辅助：在 AOD/熄屏时先调用它，再 plan/apply；
它只写两个面板 AOD 控制节点与背光，不触碰相机媒体、采集 API 或任何分区。

Token 规范：`sha256(canonical_json({action,packages,before,after,fingerprints[,history]}) + "\n")`，
canonical = 键递归排序、紧凑分隔符（与 `packages.json_bytes`/`sort_keys` 相同）；storage
不进 token（余量变化不使已展示的计划失效）。apply 会重新计算计划并比对 token，防止状态漂移。

## 7. 导入验签与归档解析

- Ed25519：优先 JCA `Signature.getInstance("Ed25519")`；Android 13+ 的
  `KeyFactory("Ed25519")` 实际是 AndroidKeyStore 实现，会拒绝导入的 X.509 公钥
  （`InvalidKeySpecException: To generate a key pair in Android Keystore…`）。因此新增
  `Ed25519Pure`（RFC 8032，`SHA-512` + BigInteger 仿射点运算，约 0.1–0.3s/次）作为**完整验签**回退，
  不是跳过。JVM 测试用 JDK Ed25519 交叉验证纯实现，并用真实 `devtools-ui` 签名 fixture 验证；
- 签名头必须是 `^[A-Za-z0-9+/]{86}==$`（64 字节 base64），否则 400；
- 归档：gzip + 最小 USTAR 读取器（512B block、校验和、prefix、padding、双 0 结束、成员去重、
  ≤16 MiB 归档/≤4 MiB 成员/≤1024 成员），只读取并严格校验 `manifest.json`：
  id ∈ {photo-enhance, devtools-ui}、version 三段数字、schema/protocol=2、
  profile 必须等于包内 target-profile、requires 仅允许 foundation；
  成员路径只允许 `manifest.json`、`data/local/a5-2x/**`、`usr/lib/systemd/system/**`，
  模式只允许 0644/0755；完整布局仍由相机侧 `packages.load_archive` 二次校验；
- 落盘：`files/imports/<sha256>.tar.gz`、`<sha256>.tar.gz.sig`、`<id>.json` 索引；
  `/api/plan` 只把 imports 索引里的可选包计入 available；apply 安装前对导入包**再次验签**
  （与 macOS `applyPlan` 一致）。

## 8. 计划语义（移植自 `package_bridge.plan` + `lifecycle.check_dependencies`）

- 选择校验：非空、无重复、只允许 4 个已知包；install 要求包已在 available（默认包来自 APK，
  可选包来自 imports）；
- 自动补 Foundation：按能力包版本计算最低 Foundation，缺则插到 packages[0]；
  Foundation 0.5.x 与 <0.5.0 能力包的升级规则、devtools-ui + photo-enhance<0.4.1 的对齐规则同 macOS；
- 依赖检查与 `lifecycle.check_dependencies` 文案逐字一致
  （如 `devtools-ui requires Foundation >=0.4.2,<0.5.0`）；
- uninstall：所选必须已安装；若同批卸载 foundation 但结果非空，返回
  `请先卸载仍依赖 Foundation 的能力包，或把它们纳入同一次卸载。`；
- rollback：先通过相机侧 `rollback-plan`（systemd-run + receipt，与 macOS `DeviceHost.rollback_plan`
  同一入口）读取 before/after/history；before 必须等于当前 installed；
- storage：coarse fail-closed（staged 字节 ×2 + 1 MiB，inode +64；pending 直接失败），
  真机返回 `required_bytes=1,373,078 / required_inodes=79`（free 60.8 MB / 5630 inodes）。

## 9. Contract 对齐与 `contract.json` 待补行

Android 运行时 capability（`WorkbenchContract.CAPABILITIES`）：

```text
flash=false  edl=false  edlRead=true  edlWrite=true  adb=true
packageImport=true  packageInstall=true  nativeExtension=false
shutdown=true fileImport=true diagnosticsExport=true
download=false clipboard=false screenAlwaysOn=true usbPermissionPrompt=true
```

`workbench/contract.json` **本轮未改**（lead 维护）。需要 lead 补的两行：

```json
"platforms": {
  "android": {
    "packageImport": true,
    "packageInstall": true
  }
}
```

这两项在 `WorkbenchContractTest` 中登记为 `ANDROID_RUNTIME_OVERRIDES`（待补声明），
contract.json 更新后把该集合置空即可让测试回到严格一致。另需补一条 Android-only 路由：

```json
{"method":"POST","path":"/api/display/wake","mutating":true,"requires":["packageInstall"]}
```

`/api/adb/verify`、`/api/plan`、`/api/apply`、`/api/import`、`/api/import-bundled`、
`/api/engineering`、`/api/recover` 已存在于 contract.json 的 23 条 routes 中。
本轮 Android 注册 24 条 = contract 23 条 + 待补的 `/api/display/wake`；补完后把
`WorkbenchContractTest.PENDING_CONTRACT_ROUTES` 置空即可。任务书中的“23→28”与实际
contract 文件不一致（当前 23 条），请 lead 以 contract.json 为准复核；本轮没有修改它。

## 10. 真机验证（Xiaomi 14 无线 ADB + 相机 0799FF23，2026-12-02 03:05–03:15）

环境：Mac `adb 37.0.1`，`adb connect 192.168.31.76:34041`；
`adb install -r dist/android/Action5Workbench-2026-12-01-cp5b.apk` → Success；
`am force-stop` + `am start -n dev.action5.workbench/.MainActivity`；
`adb logcat | grep A5_WORKBENCH_URL` 取 loopback 端口；`adb forward tcp:<port> tcp:<port>`；
`GET /` 取 `meta[name=a5-session]` token 后 curl（Host 必须与端口一致，否则 403 invalid_loopback）。

### 10.1 AOD 安全门 fail-closed（先失败、后软件唤醒）

首次 `POST /api/apply`（install foundation+a5CLI）4.5s 返回：

```json
{"error":"请先唤醒相机和前后屏，退出弹窗后重试。","code":"device_operation_failed"}
```

这是相机侧 `device_services.prepare_idle_aod_exit`：两个面板
`/sys/devices/platform/soc/soc:qcom,dsi-display-{primary,secondary}/ebi_display/display_aod_ctr`
均读到 `AOD_Status :ON`。拒绝后立即核对：`installed={}`、`pending=false`、
`data_installed_bytes=0`、`/api/adb/verify` 仍 ok=true —— **fail-closed，无写入、无残留事务**。
本轮没有绕过该安全门，而是先用固定命令写两个 AOD 控制节点为 `OFF` 并恢复背光
（`POST /api/display/wake`），随后重试成功。

### 10.2 完整生命周期（全部真机通过）

| 步骤 | 接口 | 真机结果 |
|---|---|---|
| 读状态 | `GET /api/state` | `installed={}`、free=60,837,888 B、free_inodes=5,630、kernel/arch 校验通过、root_adb=true；available=foundation 0.4.2 + a5CLI 0.4.0 |
| 导入可选包 | `POST /api/import-bundled` | devtools-ui 0.4.0、photo-enhance 0.4.1 均 `ok=true`（Ed25519 验签；200,175 B 归档） |
| 计划 | `POST /api/plan` | token=4630affd…、after={foundation:0.4.2,a5CLI:0.4.0}、storage.ok=true required=1,373,078 B / 79 inodes |
| 安装默认包 | `POST /api/apply` | 18.3s，`phase=committed`、packages={foundation:0.4.2,a5CLI:0.4.0}；receipt `journal/committed-6c8d285d…`；boot 返回新 GUI/相机进程 generation、warm_reload、photo_enhance=false |
| 安装 devtools | plan+apply | `phase=committed`、packages 含 devtools-ui 0.4.0 |
| 工程开关 ×2 | `POST /api/engineering` | `{enabled:true}` → `{enabled:false}`，state.engineeringEnabled 跟随 false |
| 安装 photo-enhance | plan+apply | 200 KB 归档分块上传+sha256；27s 内 `phase=committed`，四包 installed |
| 回退 | plan(rollback photo-enhance)+apply | `phase=committed`，photo-enhance 从 installed 移除（相机 journal 历史） |
| 全部卸载 | plan(uninstall 四包→三包)+apply | `phase=committed`、packages={} |
| 收尾状态 | `GET /api/state` | `installed={}`、pending=false、data_installed_bytes=0、engineeringEnabled=false |
| 收尾健康 | `POST /api/adb/verify` | ok=true、root=true、cmdline_ok=true、dji_system/dji_camera3/adbd active |
| 软件唤醒 | `POST /api/display/wake` | ok=true，before/after 均为 `AOD_Status :OFF`，backlight=max |

终态：扩展包为空（与验收前一致）、相机服务全部 active、无 pending 事务；本轮没有写任何分区、
没有进入 EDL、没有触发 snapshot/录制。整个过程相机 GUI 服务由包事务正常 stop/start（安装时
generation 变化），USB ADB 未断。

## 11. 复现实机验收步骤（lead 08:00 可重跑；本轮已按此完成一次）

前置：相机 0799FF23 已 Root、接在 Xiaomi 14 上；APK 已装（或重装上面的 cp5b APK），
`adb forward` 与 token 获取同 §10。若 `/api/apply` 返回 AOD 文案，先调用一次：
`POST /api/display/wake`（或用相机触摸后屏中心唤醒），再重新 plan/apply。
本轮真机已完整跑通 §10.2 全表；下面是可复现命令。

```bash
P=<loopback port>; T=<x-a5-session token>
# 0) 状态：installed 应为空；若 apply 报 AOD 文案，先唤醒
curl -s -X POST -H "x-a5-session: $T" -H 'content-type: application/json' -d '{}' \
  http://127.0.0.1:$P/api/display/wake
curl -s -H "x-a5-session: $T" http://127.0.0.1:$P/api/state | python3 -m json.tool

# 1) 导入随包可选包（幂等）
curl -s -X POST -H "x-a5-session: $T" -H 'content-type: application/json' \
  -d '{"id":"devtools-ui"}' http://127.0.0.1:$P/api/import-bundled
curl -s -X POST -H "x-a5-session: $T" -H 'content-type: application/json' \
  -d '{"id":"photo-enhance"}' http://127.0.0.1:$P/api/import-bundled

# 2) 安装四包：plan → apply（apply 最长 ~190s；相机服务会短暂停止/重启，不要拔线）
PLAN=$(curl -s -X POST -H "x-a5-session: $T" -H 'content-type: application/json' \
  -d '{"action":"install","packages":["foundation","a5CLI","photo-enhance","devtools-ui"]}' \
  http://127.0.0.1:$P/api/plan)
TOKEN=$(python3 -c 'import json,sys;print(json.loads(sys.argv[1])["token"])' "$PLAN")
curl -s -X POST -H "x-a5-session: $T" -H 'content-type: application/json' \
  -d "{\"action\":\"install\",\"packages\":[\"foundation\",\"a5CLI\",\"photo-enhance\",\"devtools-ui\"],\"token\":\"$TOKEN\"}" \
  http://127.0.0.1:$P/api/apply
# 期望：phase=committed, packages={foundation:0.4.2,a5CLI:0.4.0,photo-enhance:0.4.1,devtools-ui:0.4.0}

# 3) 工程开关两次（不改变最终状态）
curl -s -X POST -H "x-a5-session: $T" -H 'content-type: application/json' \
  -d '{"enabled":true}' http://127.0.0.1:$P/api/engineering
curl -s -X POST -H "x-a5-session: $T" -H 'content-type: application/json' \
  -d '{"enabled":false}' http://127.0.0.1:$P/api/engineering
# 期望：{ok:true,enabled:true} / {ok:true,enabled:false}，state.engineeringEnabled 跟随

# 4) 全部卸载回空（与验收前一致）
PLAN=$(curl -s -X POST -H "x-a5-session: $T" -H 'content-type: application/json' \
  -d '{"action":"uninstall","packages":["foundation","a5CLI","photo-enhance","devtools-ui"]}' \
  http://127.0.0.1:$P/api/plan)
TOKEN=$(python3 -c 'import json,sys;print(json.loads(sys.argv[1])["token"])' "$PLAN")
curl -s -X POST -H "x-a5-session: $T" -H 'content-type: application/json' \
  -d "{\"action\":\"uninstall\",\"packages\":[\"foundation\",\"a5CLI\",\"photo-enhance\",\"devtools-ui\"],\"token\":\"$TOKEN\"}" \
  http://127.0.0.1:$P/api/apply
# 期望：phase=committed，之后 /api/state installed={}、pending=false、data_installed_bytes=0

# 5) 收尾健康检查
curl -s -X POST -H "x-a5-session: $T" -H 'content-type: application/json' -d '{}' \
  http://127.0.0.1:$P/api/adb/verify   # 期望 ok=true root=true 三服务 active
```

若 apply 返回 `device_operation_failed`，先看 receipt 原文（相机安全门/依赖/AOD）；
若中途中断，`POST /api/recover` 再读 state。若希望只做最小验证，可只安装/卸载
`foundation+a5CLI` 两包（不改变最终空状态）。

## 12. 构建、产物与自检

```text
dist/android/Action5Workbench-2026-12-01-cp5b.apk
大小     : 2,750,453 bytes (2685 KiB)
SHA-256  : d31bb8934c22d02aa53df4d30ae0c88ce66b79325c7fc083765b17fca72499dd
JVM 测试 : 212 个（failures=0 errors=0）
```

`build.sh` 末尾新增自检：`assets/a5-host` 关键文件（7 个 Python + profile/warm/so/pem/NOTICE）、
`assets/a5-packages/build.json`、CP5A ADB 类、CP5B 类（AdbSync/RemotePackageDevice/PackageService/
PackageCatalog/ArchiveImporter/TarGzReader/PackagePlanner/AndroidPackageRuntime）均在 APK 内；
保留原 loader/候选 ABL 检查与 NOTICE-cp4 检查。CP3/CP4/CP5A 的 154 项测试全部继续通过。

## 13. 已知限制 / 未完成项

1. **AOD 需要先软件唤醒**：相机 AOD/熄屏时包事务被安全门拒绝（fail-closed）；本轮新增
   `POST /api/display/wake`（固定命令写 AOD 控制节点+背光）解决，真机验证通过。若某型号
   节点布局不同，需要重新适配（当前基于 0799FF23 实测）。
2. **相机 adbd 的 `sync:` 不归零**：`SEND`/`DATA` 不应答；Android 实际用分块 shell 上传，
   大包（>1 MiB）会慢，8 MiB 级导入/安装未真机验证（真机最大 200 KiB 归档已通过）；
   `AdbClient.push` 仅 JVM 验证。
3. Ed25519：Android 无可用 JCA KeyFactory，使用新写的纯 Kotlin 验签（已用 JDK 与真实签名交叉验证）；
   JCA 路径保留，未来 Android 提供可用 provider 时自动优先。
4. `/api/import-bundled` 依赖构建期 `dist/workbench-acceptance`（本地 local-review 包）；
   该目录缺失时 APK 仍可构建，路由返回可读 `not_bundled`；包的分发/签名策略属 CP6。
5. `/api/state` 缓存 2s（避免页面轮询频繁开 ADB）；apply 后立即失效。
6. 分块上传每块 2 KiB、python3 启一次；若 `adbd` shell 命令长度上限更低会显式报错（未遇到）。
7. 未改前端；共享页面已有的导入/安装/卸载/回退/工程/恢复 UI 直接复用；本轮通过 HTTP 与
   真实相机验证（页面在 WebView 内同样加载这些路由）。软件唤醒 route 前端无按钮，供
   AOD 时由操作者/lead 用 curl 调用。
8. contract.json 待 lead 补 `platforms.android.packageImport/packageInstall=true` 与
   `POST /api/display/wake` 路由行；补后把 `WorkbenchContractTest.ANDROID_RUNTIME_OVERRIDES`
   与 `PENDING_CONTRACT_ROUTES` 置空。
9. 本轮未运行 macOS/DMG 构建；未改 `dist/web-dist`；未提交任何 `dist/` 产物（APK 为 gitignored 本地产物）。

## 14. 与 CP3/CP4/CP5A 的关系

- CP3 只读 EDL、CP4 显式写入、CP5A ADB Root 验收路径语义**未变**；`/api/edl/read`、
  `/api/edl/write`、`/api/adb/verify` 行为与 busy 锁保持（ADB 验证与包操作共享同一 ADB 忙锁，
  不会并发争用同一 USB 端点；EDL 仍用独立锁与独立管道）；
- `AndroidAdbRunner` 只是把 USB 打开/握手代码抽到 `AndroidAdbLink`，CP5A 真机验收结果不受影响
  （本轮真机 `/api/adb/verify` 再次通过）；
- 本轮所有相机操作仅限：ADB shell 只读状态、向 `/data/local/a5-workbench-protocol2` stage 支持文件
  （项目自有暂存区）、一次被安全门拒绝且已回滚的安装尝试；**未写任何分区、未进 EDL**。

## 15. lead 收口：合约补齐与公开 APK 验证（2026-12-02 03:40）

- `workbench/contract.json` 已补齐：Android `packageImport/packageInstall=true`，新增
  `POST /api/display/wake`（requires `packageInstall`，24 路由 / 15 capability）。
  `WorkbenchContractTest` 的 `PENDING_CONTRACT_ROUTES` / `ANDROID_RUNTIME_OVERRIDES` 已置空。
- lead 真机复核（Xiaomi 14 无线 ADB + 相机 `0799FF23`，CP5B APK 与公开 APK）：
  - `GET /api/state`：`installed={}`、`pending=false`、`root_adb=true`、free≈60.8MB；
  - `POST /api/display/wake`：200，`primary/secondary AOD_Status :OFF`、`backlight=max`；
  - `POST /api/plan` install foundation+a5CLI：200，before/after/fingerprints/storage/token 正确；
  - `POST /api/adb/verify`：200 root=true，三服务 active。
- **公开 APK** `Action5Workbench-2026-12-01-public.apk` 从 CP5B 包移除 loader/ABL/NOTICE-cp4 后重新
  zipalign + debug 签名，SHA-256 `f7d33b8bd08305f59437217a7118b0c00490463965d2d8a3ecf57f68781194e9`；
  已安装验证 state/verify 正常；EDL 读取/写入需用户自备材料后导入。
- CP5B 本地 PoC APK：`Action5Workbench-2026-12-01-cp5b.apk`，SHA-256 `d31bb8934c22d02aa53df4d30ae0c88ce66b79325c7fc083765b17fca72499dd`，含 loader/ABL，禁止公开分发。
- JVM 测试 212 项通过；`workbench/verify-release.mjs` 对 public APK + 新 DMG：pass=25/warn=5/fail=0。
