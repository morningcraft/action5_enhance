# Action 5 工作台 Android ADB + Root 验收（CP5A，2026-12-02）

日期：2026-12-02  
分支：`feat/workbench-root-flow-20261201`（基线 HEAD `d5861b7` + 本轮 Android 改动）  
范围：Android App 内原生实现 **ADB client（USB Host）** 与 **Root 启动验收**，对应跨平台实施计划
`WORKBENCH_CROSS_PLATFORM_IMPLEMENTATION_PLAN_2026-12-01.md` 的 CP5 工作包；**本文件只覆盖 CP5A**，
CP5B（包导入/安装/卸载/回退/重启等待）明确未做。

**本回合结论：本地离线实现、154 项 JVM 测试与 APK 构建完成；本回合没有安装 APK、没有执行任何
adb/设备命令、没有连接或操作相机、没有做任何 USB 传输。真机 Root 后 ADB 验收由 lead 执行，
本文不声称真机已通过。**

## 1. 目标与验收边界

CP5A 目标（来自任务与实施计划）：

- Android USB Host 上实现 ADB transport：接口识别、CNXN/AUTH/OPEN/OKAY/WRTE/CLSE、RSA-2048
  主机认证、`shell:` 服务、固定只读命令；
- Root 相机 boot 后检测 `adb-ready`：`phase=root_adb`，串联现有 `GET /api/prepare` /
  `GET /api/prepare/usb-state`；
- Root 验收：`id` = `uid=0(root)`、`/proc/cmdline` 同时含 `mp_state=engineering` 与
  `androidboot.secure_debug=1`、`dji_system`/`dji_camera3`/`adbd` 均为 active、读取 `boot_id`、
  记录连接/命令耗时；
- `POST /api/adb/verify` 返回契约化 shape；capability `adb=true`（`edlRead`/`edlWrite` 保持
  true，`edl`/`packageImport`/`packageInstall` 仍 false）；
- JVM 测试（无真机）覆盖协议、状态机、AUTH、shell 解析与 Root 判定；现有 111 项测试继续通过。

明确不做（CP5A 边界）：

- **不做包管理**：不导入/安装/卸载/回退，不读扩展包状态（CP5B）；
- 不新增任何**写**命令：Root 验收只跑 4 条固定只读命令，不重启、不改分区、不动 `/data`；
- 不安装 APK、不连接/操作相机、不执行主机 adb 命令（由 lead 真机执行）；
- 不改 `workbench/web`、`local-server.mjs`、`workbench/contract.*`、根 `tests/`、macOS 目录、
  `dist/web-dist`；共享前端与合约由 lead 维护；
- 不碰 EDL 读写路径语义（CP3/CP4 保持不变，ADB 验证使用独立 USB 管道与独立 busy 锁）。

## 2. 实现总览

新增/修改的 Android 侧文件（全部在 `workbench/android/**`）：

```text
workbench/android/app/src/main/java/dev/action5/workbench/
  AdbProtocol.kt          # 新增：ADB 包/CRC/magic、RSA-2048 adb 公钥格式、AUTH、CNXN、shell v2/legacy
  AdbRootVerification.kt  # 新增：固定 4 条只读命令、id/cmdline/services/boot_id 判定、结果与 runner 接口
  AndroidAdbRunner.kt     # 新增：USB Host 枚举/20s 等待 ADB 接口/权限/open/claim/bulkTransfer/Files 密钥
  UsbClassifier.kt        # 修改：UsbInterfaceInfo、ADB 接口(FF/42/01)识别、adb-ready/root_adb、serial 提取
  UsbMonitor.kt           # 修改：读取接口描述符，按接口感知的 target 申请 USB 权限
  WorkbenchContract.kt    # 修改：adb=true；新增 POST /api/adb/verify（requires adb）
  WorkbenchServer.kt      # 修改：/api/adb/verify、独立 adbBusy、/api/prepare 的 adb/root_adb 字段
  MainActivity.kt         # 修改：接线 AndroidAdbRunner（ADB 验证与 EDL 读写互不共用锁）
  res/xml/device_filter.xml # 修改：0x2CA3 全产品自动打开（Root 复合设备 PID 可能变化）
workbench/android/app/src/test/java/dev/action5/workbench/
  AdbTestFixtures.kt      # 新增：脚本化虚拟 adbd（CNXN/AUTH/OPEN/WRTE/OKAY/CLSE）+ 假 BulkTransport
  AdbProtocolTest.kt      # 新增：22 项包/CRC/AUTH/公钥/状态机/shell 测试
  AdbRootVerificationTest.kt # 新增：8 项 Root 判定/解析/超时/固定命令测试
  UsbClassifierTest.kt    # 修改：+7 项 ADB 接口/root_adb/serial/误判测试（9→16）
  WorkbenchServerTest.kt  # 修改：+5 项 /api/adb/verify 与 prepare root_adb 测试（20→25）
  WorkbenchContractTest.kt# 修改：adb 运行时覆盖、待补路由容忍（4→5）
workbench/android/build.sh # 修改：cp5 APK、CP5 ADB 类 dex 自检（保留 loader/ABL 资产检查）
release/WORKBENCH_ANDROID_CP5_2026-12-01.md # 本文件
```

分层原则与 CP3/CP4 相同：**协议/认证/判定全部是无 Android import 的纯 Kotlin**，可在 JVM 上跑
完整虚拟 adbd；Android 层只负责 USB Host、接口/端点/权限与私钥文件。

## 3. ADB 接口识别（USB Host）

Android 端不能调用主机 `adb`：App 是 USB **Host**，相机是 USB **Device**，因此必须自己识别
Root 后 `adbd` 暴露的 USB 功能接口。

| 规则 | 值 | 说明 |
|---|---|---|
| ADB interface | class `0xFF` / subclass `0x42` / protocol `0x01` | Android `adbd` 的标准 ADB 功能描述符 |
| 排除 fastboot | class `0xFF` / subclass `0x42` / protocol `0x03` | 不当作 ADB |
| 排除 DJI 私有图像口 | class `0xFF` / subclass `0x43` / protocol `0x01` | 非 Root 普通 USB 的 BULK Interface，**不**判 root |
| 候选设备 | vendor `0x2CA3`（DJI）或 `0x05C6`（Qualcomm）**且**存在 ADB interface | 只有检测到真实 ADB interface 才置 `adb-ready` |
| serial | product 字符串 `SN:([0-9A-Fa-f]{8})` → USB iSerial → `deviceName` | 页面与 `/api/adb/verify` 显示用 |

- `UsbMonitor` 从 `UsbDevice.getInterface(i)` 读取每个接口的 class/subclass/protocol，填入纯数据
  `UsbDeviceInfo.interfaces`；`UsbClassifier.classifyDevice()` 先看接口再看 VID/PID。
- **非 Root 相机不会误判**：普通 DJI 私有口（`2CA3:0025`，接口 `FF/FF/30` + `FF/43/01`）仍是
  `dji-normal-no-adb` / `phase=ordinary`；只有真的出现 `FF/42/01` 才是 `adb-ready`。
- **Root boot 后可能先出现普通 DJI 口再出现 ADB 口**：`POST /api/adb/verify` 在打开设备前轮询
  `UsbManager` 最多 **20 秒**（250 ms 间隔），期间刷新 USB 状态；`GET /api/prepare` 每 5 秒的
  轮询也会在 ADB 接口出现时自动翻转状态。
- 若 ADB 设备已出现但未授权：请求系统 USB 权限弹窗。轮询到期仍未授权 → 返回
  `409 adb_verify_failed`，message 含“请在系统弹窗允许访问 USB 设备”。
- 多台 ADB 设备 → `409`（只允许一台相机）。

`device_filter.xml` 中额外加入 `<usb-device vendor-id="11427" />`（0x2CA3 任意 PID），使 Root
复合设备在 PID 变化时仍能自动拉起工作台。该条目只影响“插入 USB 时自动打开 App”，不改变分类。

## 4. ADB 协议实现

### 4.1 包格式（24 字节头 + payload，全部小端）

| 偏移 | 字段 | 说明 |
|---|---|---|
| 0 | `command` u32 | CNXN `0x4e584e43` / AUTH `0x48545541` / OPEN `0x4e45504f` / OKAY `0x59414b4f` / WRTE `0x45545257` / CLSE `0x45534c43` |
| 4 | `arg0` u32 | 命令相关（local-id / AUTH type / …） |
| 8 | `arg1` u32 | 命令相关（remote-id / maxdata / …） |
| 12 | `data_length` u32 | payload 字节数，上限 256 KiB |
| 16 | `data_crc32` u32 | payload 的标准 CRC-32（IEEE） |
| 20 | `magic` u32 | `command ^ 0xFFFFFFFF` |

- `AdbPacketCodec.encode/decode` 严格校验长度、magic、CRC；接收侧 `AdbPacketReader` 处理
  `bulkTransfer` 任意分块、超时/短读，并按总 deadline 拼包。
- CNXN `maxdata = 256 * 1024`；host banner 固定：
  `host::features=shell_v2,cmd,stat_v2,ls_v2,fixed_push_mkdir,apex,abb,abb_exec,remount_shell,track_app,sendrecv_v2`。
- 设备 CNXN banner（`device::…;features=…`）解析后保存；`features` 决定 shell 是否用 shell_v2。

### 4.2 连接与 AUTH（RSA-2048）

1. 发送 CNXN → 循环收包：
   - `CNXN`：握手完成，记录 device banner / features / connect 耗时；
   - `AUTH`：进入 RSA 认证（见下）；
   - 其它命令：可读协议错误。
2. AUTH 策略：
   - 设备发 `AUTH type=1`（20 字节 token）→ App 用私钥做 **SHA-1 DigestInfo 的 PKCS#1 v1.5
     裸签名**，回 `AUTH type=2`。token 本身已是 SHA-1 摘要，所以不能再用 `SHA1withRSA`
     二次哈希；实现用 `Cipher RSA/ECB/PKCS1Padding` + `DigestInfo(SHA-1)||token`，这正是
     `adbd` 的 `RSA_verify(NID_sha1, token)` 语义。
   - 若 token 为空 → 回 `AUTH type=3`（524 字节 adb 公钥）。
   说明：任务书写“AUTH type=2 回 524 字节 public key”；真实 ADB 协议是 **type=2 = 256 字节
   RSA 签名、type=3 = 524 字节公钥**（`adbd` 对 type=2 走 `RSA_verify(NID_sha1)`）。实现按
   真实协议，并保留 token 为空时回 type=3 的兼容分支。
   - 最多 3 轮；仍被要求重新签名 → `400`，message 提示相机未信任本机公钥、可导入已授权
     `adbkey`（见 §11）。
   - AUTH 失败/无密钥 → 可读错误，不会死循环。
3. **adb 公钥 524 字节格式**（`AdbPublicKeyFormat`）：`u32 len=524`、`u32 n0inv`、
   `n[256]` 小端、`rr[256] = 2^4096 mod n` 小端、`u32 exponent`；`n0inv = -1/n[0] mod 2^32`。
   单测校验长度、模数、Montgomery 常量与指数。
4. 私钥来源（`RsaAdbAuth.loadOrCreate(filesDir/adb/adbkey)`）：
   - 首次运行生成 RSA-2048 并持久化为 PKCS#8 PEM（与桌面 `~/.android/adbkey` 同格式）；
   - 若文件已存在则直接加载（支持 PEM 或裸 PKCS#8 DER），因此可把**已被相机授权的**
     桌面 adbkey 拷进 App 私有目录复用（见 §11）；
   - 文件仅保存在 App 私有目录，不是硬件密钥库。

### 4.3 shell 服务

- 连接成功后，每条命令单独 OPEN 一个连接（host local-id 递增）：
  - 设备 banner 含 `shell_v2` → 服务串 `shell,v2,raw:<command>`，按 AOSP shell protocol v2
    解析（5 字节头 `id + u32 length`；stdout=1 / stderr=2 / exit=3 / close-stdin=4）；
  - 若设备拒绝 `shell,v2`（OPEN 后直接 CLSE）→ 自动回退 `shell:<command>` 传统流，
    stdout/stderr 合并、无 exit code；
  - 设备不声明 `shell_v2` → 直接 `shell:<command>`。
- 对每个设备 `WRTE` 回 `OKAY`；设备 `CLSE` 后回 `CLSE` 并结束；每命令超时 **30 秒**，输出保留
  上限 **1 MiB**（超出继续排空但不保留，标记 truncated）。
- **命令只能来自代码常量**：`AdbClient.shell()` 由 `AdbRootVerification` 调用；HTTP 请求体里
  没有命令字段，无法注入自定义 shell。

## 5. 固定 Root 验收命令与判定

命令集合固定为（`AdbRootVerification`，按顺序执行）：

```text
id
cat /proc/cmdline
cat /proc/sys/kernel/random/boot_id
for s in dji_system dji_camera3 adbd; do printf "%s=" $s; systemctl is-active $s 2>/dev/null; done
```

| 判定 | 规则 |
|---|---|
| root | `id` 输出匹配 `(^|\s)uid=0\(root\)` |
| cmdline_ok | `/proc/cmdline` **同时**包含 `mp_state=engineering` 与 `androidboot.secure_debug=1` |
| services | 解析 `name=state`；`dji_system`/`dji_camera3`/`adbd` 三项都必须是 `active`（缺失记 `unknown`） |
| boot_id | `/proc/sys/kernel/random/boot_id` 去空后非空 |
| ok | 以上全部通过；否则 `400 adb_verify_failed`，message 给出第一处不符合项 |

不执行写命令、不重启、不读取/修改任何分区或包状态。`timings` 记录
`connect_ms`（CNXN 发出到 device CNXN 收到，含 AUTH 往返）与 `shell_ms`（4 条命令总耗时）。

## 6. Android 状态：`GET /api/prepare` / `GET /api/prepare/usb-state`

当相机以 ADB 接口枚举（`adb-ready`）时：

- `state.phase = "root_adb"`、`state.serial = <SN>`；
- `usb_state.state = "adb-ready"`，`message` = “Root ADB 已连接；可验证 Root 状态…”，
  未授权时 `message`/`authorization_hint` = “请在系统弹窗允许访问 USB 设备”；
- `dependencies.adb = true`；
- `adb = {ready:true, state:"adb-ready", serial:"…"}`；**非 ADB 状态时 `adb` 为 JSON `null`**
  （共享页面 `!!prepare.adb` 只在真 ADB 时为真，不会把普通 USB 误判成 Root）；
- `data_guard.message` 改为“已连接 Root ADB；扩展包状态读取（CP5B）尚未实现，默认不写
  userdata。”；
- `restore_pending` / `boot_session` / `boot_verification` / `preparation_result` **仍然不返回**，
  避免共享前端进入 macOS 恢复等待状态；`inventory.mode` 仍为 `android`，EDL/刷机动作保持禁用；
- `GET /api/prepare/usb-state` 同步返回 `state=adb-ready`。

普通 DJI USB（无 ADB 接口）保持 `phase=ordinary` / `dji-normal-no-adb`；9008/900e 不变。
“Root 验收”是显式操作（`POST /api/adb/verify`），**不会**在每 5 秒的 prepare 轮询里自动执行。

## 7. HTTP API `POST /api/adb/verify`

请求：body 可省略、`{}` 或任意 JSON 对象（不读取命令/路径/包名）。`x-a5-session` 沿用共享校验。

成功 200：

```json
{
  "ok": true,
  "contract_version": 1,
  "serial": "0799FF23",
  "root": true,
  "id": "uid=0(root) gid=0(root) groups=0(root) context=u:r:su:s0",
  "cmdline_ok": true,
  "cmdline": "console=ttyMSM0 ... mp_state=engineering androidboot.secure_debug=1 ...",
  "services": {"dji_system": "active", "dji_camera3": "active", "adbd": "active"},
  "boot_id": "……",
  "timings": {"connect_ms": 123, "shell_ms": 45},
  "authorized": true
}
```

失败（400/409，共享错误形状）：

```json
{"error": "可读错误信息", "code": "adb_verify_failed", "contract_version": 1}
```

| HTTP | 触发条件 | 典型 message |
|---|---|---|
| 409 | 20 秒内未检测到 ADB 接口 | 未检测到 Root ADB 设备 / 相机仍以普通 DJI USB 枚举 / 相机仍在 9008 |
| 409 | ADB 设备存在但 USB 权限未授予 | 请在系统弹窗允许访问 USB 设备 |
| 409 | 已有另一次 ADB 验证在运行 | 已有 ADB Root 验证正在进行 |
| 400 | 设备要求 AUTH 但无可用私钥 / 连续 3 轮未信任 | 相机未信任本机 adb 公钥…（见 §11） |
| 400 | 协议错误 / 连接超时 / shell 超时 / CRC / magic | 可读协议错误 |
| 400 | Root 验收不通过 | `Root 验收未通过：` + 具体项（uid / cmdline / 服务 / boot_id） |
| 400 | 请求体不是 JSON 对象 | `operation_failed` |
| 404 | runner 未注入（仅测试/防御路径） | `capability_unavailable` |

- **与 EDL 单会话锁分开**：`/api/adb/verify` 使用独立 `adbBusy`，不获取 `edlBusy`；测试
  `adb verify does not take the edl session lock` 断言 ADB 验证阻塞时 `/api/edl/read` 仍能
  正常返回。物理上相机要么在 9008、要么在 ADB，不会同时存在两条会话。
- 语义上 ADB 验证是只读操作，但路由在合约中按 `mutating:true` 登记（与 `/api/edl/read`
  一样按“占用设备/可能有副作用”从严处理，要求 session + 明确按钮/curl 触发）。

## 8. Capability / 路由 / `contract.json` 需 lead 补的变更

- `WorkbenchContract.CAPABILITIES`（15 项）：`adb=true`；`edlRead=true`、`edlWrite=true`；
  `edl=false`、`flash=false`、`packageImport=false`、`packageInstall=false`、
  `nativeExtension=false`；其余不变。
- `WorkbenchContract.ROUTES`：22 → **23** 条，新增
  `POST /api/adb/verify`，`requires=["adb"]`。
- **`workbench/contract.json` 本回合没有改**（由 lead 维护）。lead 需要补两处，之后
  `WorkbenchContractTest` 会自动转入严格比对：

```json
// 1) platforms.android 中
"adb": true,

// 2) routes 数组中（建议放在 /api/edl/write 之后）
{
  "method": "POST",
  "path": "/api/adb/verify",
  "mutating": true,
  "requires": ["adb"]
}
```

在 lead 补齐之前，`WorkbenchContractTest` 允许且仅允许这一个“待补路由”与
`edlRead/edlWrite/adb` 三个 Android 运行时覆盖；任何其它漂移仍会失败。
`GET /api/prepare` 的 root_adb 字段不需要改合约（`prepare` 本就无 schema 限制）。

## 9. JVM 测试（无真机）

```bash
cd workbench/android
rm -rf app/build
./build.sh    # 测试 → assembleDebug → APK 打包/资产/类自检
```

结果（退出码 0）：

| 项 | 值 |
|---|---|
| JVM 测试 | **154 个，0 failures / 0 errors**（CP4 111 + 本轮新增 43） |
| 单测明细 | `AdbProtocolTest` 22、`AdbRootVerificationTest` 8、`UsbClassifierTest` 16、`WorkbenchServerTest` 25、`WorkbenchContractTest` 5、`EdlProtocolTest` 26、`EdlReadSessionTest` 5、`EdlWriteProtocolTest` 17、`EdlWriteSessionTest` 10、`GptTest` 15、`JsonTest` 5 |

新增测试覆盖：

- **包/CRC**：IEEE CRC32 标准向量；24 字节头逐字段与 LE/magic；encode/decode roundtrip；
  损坏 magic / 损坏 CRC / 截断 / 超 256 KiB 全部拒绝；CNXN 固定 feature 串与 maxdata。
- **RSA/AUTH**：SHA-1 DigestInfo PKCS#1 v1.5 签名可被公钥验证（错误 token 失败）；
  524 字节 adb 公钥布局（len/n0inv/模数/rr/指数）；PEM 持久化与重载；导入桌面 adbkey
  格式；AUTH 成功/无密钥/连续拒绝/握手超时。
- **状态机**：CNXN 完成、banner features 解析；shell v2 的 OPEN/OKAY/WRTE/OKAY/CLSE、
  stdout/stderr/exit code、host 对每个 WRTE 回 OKAY；无 shell_v2 的传统流回退；
  v2 被拒后回退 `shell:`；1 MiB 输出上限；shell 超时；OPEN 即 CLSE 的错误路径。
- **Root 判定**：全通过；非 root uid；cmdline 缺任一关键字；服务 inactive/缺失；boot_id
  为空；CRLF/噪声行解析；shell 超时；固定命令集不含 write/reboot/mount/pm/dd 等词。
- **USB/HTTP**：ADB 接口 → `adb-ready`/`root_adb`；普通 DJI 私有口不误判；05C6 gadget；
  非目标厂商 ADB 口不误判；未授权提示；多台；serial 提取；`/api/prepare` root_adb shape
  （无 restore/boot 字段）；`/api/adb/verify` 成功 shape、失败映射、非法 body、缺 runner、
  GET 方法；ADB 验证不占 EDL 锁、同 ADB 并发 409；capability/路由漂移与待补路由容忍。

## 10. 构建与 APK（本回合）

环境与 CP2–CP4 相同（JDK 21 / android-36 / build-tools 35.0.0 / Gradle 8.13 / 离线依赖）。

| 项 | 值 |
|---|---|
| APK | `dist/android/Action5Workbench-2026-12-01-cp5.apk` |
| 大小 | **2,050,221 bytes（2002 KiB）** |
| SHA-256 | **`9a6cc7517d135c5f3c8b9fea9500171836c2aa8d7fa0a6fb53a74d2d7ca4c537`** |
| 可复现性 | `rm -rf app/build` 后连续两次 clean 构建得到同一 SHA-256 |
| 签名 | Android Debug（非发布签名，与 CP2–CP4 相同） |
| package / 版本 | `dev.action5.workbench` / versionCode `20261201` / versionName `2026-12-01` / minSdk 26 / targetSdk 35 |
| APK 内前端 | `assets/web/{index.html,app.js,style.css,manifest.json}`；`web_dist_sha256=46bd4b07…`（本轮未改 `workbench/web` / `dist/web-dist`；lead 更新前端后重建会使 APK SHA 变化） |
| APK 内 loader | 是，1,768,340 B，SHA-256 `b85fb0e6…`（与 CP4 相同，本地 PoC，不可分发） |
| APK 内候选 ABL | 是，1,048,576 B，SHA-256 `b5c0ce…`（与 CP4 相同，本地 PoC，不可分发） |
| APK 内材料声明 | 是，`assets/edl/NOTICE-cp4.txt`（682 B，loader/ABL 仅限本地 PoC） |
| dex 自检 | build.sh 校验 `AdbClient`/`AdbRootVerification`/`AndroidAdbRunner`/`RsaAdbAuth`/`AdbPacketCodec` 均在 dex 中；无 JUnit/Gson 残留 |

**本次构建只构建，不执行 `adb install`**；APK 安装与真机验收由 lead 执行。

## 11. 真机验证步骤（交给 lead，在 CP4 Root 之后）

前置：CP4 写入完成、相机已正常启动（cmdline 应为 engineering/secure_debug）、用 USB-C 数据线
把相机接到 **Xiaomi 14**（工作台手机）；手机通过无线 ADB 已连接（示例 `192.168.31.76:34041`）；
工作台 App 在前台（本版本无前台服务，验证期间别锁屏/切走）。

```bash
export ANDROID_HOME=/Users/raven/dev/FG2508WB-connect/research/private/tools/runtime/android-sdk
ADB="$ANDROID_HOME/platform-tools/adb"
SERIAL=192.168.31.76:34041
PORT_SERIAL="$SERIAL"

"$ADB" connect "$SERIAL"

# 1. 安装 CP5 APK（调试签名；-r 覆盖，不要清数据）
"$ADB" -s "$SERIAL" install -r --user 0 \
  /Users/raven/dev/action5_enhance/dist/android/Action5Workbench-2026-12-01-cp5.apk

# 2. 启动 App，读取 loopback 端口
"$ADB" -s "$SERIAL" shell am start -n dev.action5.workbench/.MainActivity
"$ADB" -s "$SERIAL" logcat -d -s Action5Workbench:I | grep A5_WORKBENCH_URL | tail -1
PORT=<上一条输出中的端口>

# 3. 端口转发 + 读取 48 位 session token
"$ADB" -s "$SERIAL" forward tcp:"$PORT" tcp:"$PORT"
TOKEN=$(curl -s "http://127.0.0.1:$PORT/" \
  | grep -o 'name="a5-session" content="[0-9a-f]*"' | grep -o '[0-9a-f]\{48\}')

# 4. 先看设备状态：应出现 phase=root_adb / usb_state.state=adb-ready / adb.ready=true
curl -s -H "x-a5-session: $TOKEN" "http://127.0.0.1:$PORT/api/prepare" | python3 -m json.tool

# 5. Root 验收（保持 App 前台；20 秒等待 + 4 条命令，通常数秒）
curl -s -X POST -H "x-a5-session: $TOKEN" -H "content-type: application/json" \
  -d '{}' "http://127.0.0.1:$PORT/api/adb/verify" | python3 -m json.tool

# 6. 并行看 App 日志（ADB 握手 / AUTH / 结果 / 错误）
"$ADB" -s "$SERIAL" logcat -s Action5Workbench:I
```

也可以直接在手机页面操作：若 lead 的前端新增了“验证 Root ADB”按钮，页面在相机 Root 后显示
页面按钮并调用 `/api/adb/verify`；未加按钮前用上面的 curl 即可。

期望（`0799FF23` 已按 CP4 完成二次 Root 时）：

- `/api/prepare`：`phase=root_adb`、`usb_state.state=adb-ready`、`serial=0799FF23`、
  `dependencies.adb=true`、`adb.ready=true`；
- `/api/adb/verify` HTTP 200，`ok:true`、`root:true`、`id` 含 `uid=0(root)`、
  `cmdline_ok:true` 且 cmdline 含 `mp_state=engineering` / `androidboot.secure_debug=1`、
  `services` 三项 `active`、`boot_id` 非空、`authorized:true`；
- logcat：`ADB: CNXN 握手完成` →（如需）`ADB: 对设备 AUTH token 签名` → `ADB: Root 验收通过`。

**AUTH 预置 fallback（相机可能只信任桌面 adbkey 时）**：本工程实现完整的 RSA 认证，但
App 首次生成的钥匙对相机是新的；若工程 `adbd` 仍要求“已授权钥匙”（`secure_debug=1` 下可能
免认证，也可能不免），可把 Mac 上已被相机授权的 `~/.android/adbkey` 放进 App 私有目录再重试：

```bash
# 调试版 APK 是 debuggable，可用 run-as 写入 App 私有目录；无需 root 手机
"$ADB" -s "$SERIAL" shell "run-as dev.action5.workbench sh -c 'mkdir -p files/adb && cat > files/adb/adbkey'" \
  < ~/.android/adbkey
"$ADB" -s "$SERIAL" shell run-as dev.action5.workbench ls -l files/adb

# 然后再点一次 / 再 curl 一次 /api/adb/verify（每次验证都会重新读取该文件）
```

安全说明：`adbkey` 是私钥，只放在 App 私有目录（`/data/data/dev.action5.workbench/files/adb/adbkey`）；
不要把私钥提交仓库或放进 APK。若相机两条路都不接受新钥匙，真机 CP5A 验收会停在 `400
adb_verify_failed`，需要 lead 决定是否在相机侧预置公钥（root 下写
`/data/misc/adb/adb_keys`，属于设备操作，不在本代码回合范围）。

**App 公钥预授权 fallback（相机只认 adb_keys 白名单时）**：每次 `/api/adb/verify` 启动时，
App 会先把自己**公钥**（不是私钥）打到 logcat 一行，便于 lead 在相机 root shell 里预授权：

```bash
# 取 App 公钥（格式即 adb_keys 行：<base64 pubkey> action5-workbench@android）
"$ADB" -s "$SERIAL" logcat -d -s Action5Workbench:I | grep "ADB: adb 公钥" | tail -1

# 以下为设备侧操作（需相机 root shell；由 lead 决定是否执行，本代码回合没有做）：
#   把上一步的 "<base64> action5-workbench@android" 追加到相机
#   /data/misc/adb/adb_keys，然后重新触发一次 App 端验证
```

公钥写入 `adb_keys` 后，App 用对应私钥签 AUTH token 即被相机接受。该 fallback 不改变
`secure_debug=1` 免认证时的主路径，只作为“相机仍强制钥匙白名单”时的兜底。

**状态诊断（只读，由 lead 执行）**：若页面长时间不出现 `adb-ready`，可在手机上查看相机 USB
描述符：

```bash
"$ADB" -s "$SERIAL" shell 'for d in /sys/bus/usb/devices/*/; do printf "%s " "$d"; cat "$d/idVendor" "$d/idProduct" 2>/dev/null; done'
"$ADB" -s "$SERIAL" shell 'for i in /sys/bus/usb/devices/*:*/; do echo "$i"; cat "$i/bInterfaceClass" "$i/bInterfaceSubClass" "$i/bInterfaceProtocol" 2>/dev/null; done'
```

应能看到某个设备下存在 `ff 42 01` 的接口；若相机以别的 VID（例如 Google ADB gadget）或
别的接口号出现，把实际值反馈给代码方扩展 `UsbClassifier.isAdbCandidate` 的候选表。

## 12. CP5B 明确未做（留给后续）

- 扩展包导入/安装/卸载/回退（`/api/import`、`/api/apply`、`/api/plan`、`/api/recover` 等）；
- 扩展包状态读取（`/api/state` 的 installed/available 仍为空，`extensions_installed` 仍 null）；
- 安装进度、重启等待、reconnect 状态机、会话回滚；
- 能力包文件选择（SAF 已具备基础 `onShowFileChooser`，但本回合未接入导入流程）；
- capability `packageImport` / `packageInstall` 保持 **false**，扩展包标签页在 Android 仍隐藏。

CP5A 只解决“Root 之后 App 能不能 Native 连上相机 ADB 并验收 Root 状态”；CP5B 才做包管理。

## 13. 未验证项与已知风险

需真机验证（本回合全部未测）：

- **相机 Root 后 USB 枚举形态**：实际 VID/PID、接口集合、ADB 接口是否 `FF/42/01`、是否在
  当前 configuration 中。若枚举成其它 VID 或接口号，`adb-ready` 不会出现（需要扩展候选表）。
- **AUTH 是否被接受**：工程 `adbd` 在 `androidboot.secure_debug=1` 下可能免认证，也可能只
  信任已授权钥匙；后者需 §11 的 adbkey 预置 fallback。
- **shell 服务形态**：`shell,v2,raw:` 在真机 `adbd` 上是否可用（不可用会自动回退
  `shell:` 传统流）；`raw` 模式是否按预期不分配 pty。
- Android USB Host 上 256 KiB `maxdata` 的 bulk 读写稳定性；本次命令输出都很小。
- 20 秒等待窗口是否足够（Root 启动后 adbd 就绪时间）；不足时页面轮询仍会在之后翻转状态，
  再手动调用验证即可（可调 `AndroidAdbRunner.ADB_WAIT_TIMEOUT_MS`）。
- USB 权限弹窗能否在相机 Root 复合设备上正常出现/允许。

已知风险：

1. **本轮没有真机证据**：所有“通过”仅指 JVM 测试与构建；真机结论由 lead 的 CP5 验证给出。
2. **AUTH 钥匙信任是最大不确定项**：新 App 钥匙通常不被相机信任；fallback 见 §11，若仍失败
   需设备侧预置公钥或改用已授权钥匙分发策略（安全与许可需再评审）。
3. **VID/PID/接口假设**：只接受 `0x2CA3`/`0x05C6` + `FF/42/01`。若 root 相机以 `0x18D1`
   等标准 Android gadget VID 枚举，会漏检；这是有意的保守策略（避免把别的 ADB 设备当相机）。
   真机确认后只需扩展 `isAdbCandidate` 并补测试。
4. **USB 配置（configuration）**：Android `UsbDevice.getInterface()` 只列当前 configuration 的
   接口；若 ADB 功能在另一 configuration 需切换配置（当前实现不做），需真机评估。
5. **无前台服务**：验证期间 App 退后台可能被系统回收；保持前台（与 CP4 相同的既有风险）。
6. **`/api/prepare` 在 USB 权限未授予时仍显示 phase=root_adb**（状态基于接口描述符，权限是
   另一维度）；页面可能先显示“Root ADB 已连接”同时弹权限框。实际验证路由会正确处理权限。
7. **contract.json 漂移**：共享文件仍 22 路由 / android.adb=false；Android 运行时 23 路由 /
   `adb=true`。lead 补 §8 两行后一致；测试对“待补路由”有显式白名单，不会静默漂移。
8. **APK 仍包含 CP4 本地 PoC 材料**（Qualcomm loader + 自建 ABL）：不可随公开包分发，
   CP6 必须改为用户自备/导入。
9. ADB 验证与 EDL 会话物理互斥：9008 模式下不存在 ADB 接口；路由不取 EDL 锁是设计选择
   （两者不可能同时成功占用同一设备），测试保证锁不互相阻塞。
10. 固定命令依赖相机系统有 `systemctl`；缺失时对应服务会显示 `unknown` → 验收失败，属于
    预期（说明系统服务状态无法确认）。
11. 输出上限 1 MiB / 30 秒超时：异常大输出会截断并标记 `truncated`，验收判定不受影响
    （命令输出都很小）。
12. 未实现 sync/push 服务：CP5A 不需要；CP5B 安装扩展包时再按需实现 `sync:`/`abb` 等。

## 14. 文件清单

| 路径 | 说明 |
|---|---|
| `workbench/android/app/src/main/java/dev/action5/workbench/AdbProtocol.kt` | 新增：ADB 包/CRC/magic、RSA-2048 公钥格式与 AUTH、CNXN、shell v2/legacy 客户端 |
| `workbench/android/app/src/main/java/dev/action5/workbench/AdbRootVerification.kt` | 新增：固定只读命令、Root/cmdline/服务/boot_id 判定、结果/runner 接口 |
| `workbench/android/app/src/main/java/dev/action5/workbench/AndroidAdbRunner.kt` | 新增：USB Host ADB 接口轮询/权限/claim/bulkTransfer/私钥加载 |
| `workbench/android/app/src/main/java/dev/action5/workbench/UsbClassifier.kt` | 修改：接口描述符、ADB 识别、adb-ready/root_adb、serial |
| `workbench/android/app/src/main/java/dev/action5/workbench/UsbMonitor.kt` | 修改：读取接口描述符，接口感知的权限申请 |
| `workbench/android/app/src/main/java/dev/action5/workbench/WorkbenchContract.kt` | 修改：adb=true + `POST /api/adb/verify` |
| `workbench/android/app/src/main/java/dev/action5/workbench/WorkbenchServer.kt` | 修改：ADB 验证路由、独立 busy 锁、prepare root_adb 字段 |
| `workbench/android/app/src/main/java/dev/action5/workbench/MainActivity.kt` | 修改：接线 AndroidAdbRunner |
| `workbench/android/app/src/main/res/xml/device_filter.xml` | 修改：0x2CA3 全产品自动打开 |
| `workbench/android/app/src/test/java/dev/action5/workbench/AdbTestFixtures.kt` | 新增：虚拟 adbd + 假传输 |
| `workbench/android/app/src/test/java/dev/action5/workbench/AdbProtocolTest.kt` | 新增：22 项协议测试 |
| `workbench/android/app/src/test/java/dev/action5/workbench/AdbRootVerificationTest.kt` | 新增：8 项 Root 判定测试 |
| `workbench/android/app/src/test/java/dev/action5/workbench/UsbClassifierTest.kt` | 修改：+7 项 |
| `workbench/android/app/src/test/java/dev/action5/workbench/WorkbenchServerTest.kt` | 修改：+5 项 |
| `workbench/android/app/src/test/java/dev/action5/workbench/WorkbenchContractTest.kt` | 修改：+1 项 / adb 覆盖 |
| `workbench/android/build.sh` | 修改：cp5 APK、ADB 类 dex 自检 |
| `dist/android/Action5Workbench-2026-12-01-cp5.apk` | 本地构建产物（gitignored） |
| `release/WORKBENCH_ANDROID_CP5_2026-12-01.md` | 本文件 |

未改：`workbench/web/**`、`workbench/local-server.mjs`、`workbench/contract.*`、根 `tests/**`、
macOS 目录、`dist/web-dist/**`。

## 15. 与 CP3 / CP4 的关系

- CP3 只读 EDL：Sahara/Firehose/GPT/备份/reset 路径**语义未变**，`/api/edl/read` 仍只读；
  CP3 的 79 项测试与 CP4 的 111 项测试全部继续通过。
- CP4 写入：`/api/edl/write`、`edlWrite` capability、回滚语义未变；CP4 的候选 ABL/loader
  资产打包/自检保留。
- CP5A 只是在同一 App 内新增**第三个独立 USB 会话类型**（ADB Root 验证）：不共享 EDL 锁、
  不触碰 Firehose、不写任何分区；CP4 真机写入后的启动验收可以继续用 Mac ADB，也可以改用
  本版本 App 的 `/api/adb/verify`。

## 12. 2026-12-02 真机尝试：ADB 接口已识别，CNXN 握手未通

CP4 写入并二次 Root 后，相机改接 Xiaomi 14，CP5 APK 能正确识别 ADB 接口：

- `/api/prepare`：`phase=root_adb`、`usb_state.state=adb-ready`、`state.serial=0799FF23`；
- Android USB 描述符：`configuration=BULK_ADB`、interface 0 `ADB Interface`（class 0xFF/subclass 0x42/protocol 0x01）、bulk OUT 0x01 / IN 0x81、max packet 1024；
- App 成功 claim interface，并把 CNXN 136 字节写入端点（logcat：`USB bulk OUT 136 字节已发送`）。

但 **adbd 没有回 AUTH/CNXN**，10 秒超时：

```json
{"error":"ADB 连接超时：10 秒内没有收到设备 CNXN 响应。请确认相机已 Root 启动、adbd 已运行，并重新插拔 USB。","code":"adb_verify_failed"}
```

已尝试并排除/未解决：

1. claim 后 `setInterface(alt 0)` + ClearFeature ENDPOINT_HALT（setInterface=true, clearOut=0, clearIn=0）；
2. CNXN 每秒重发（第二次写成功，第三次写被端点拒绝）；
3. 在 Mac 上用 pyusb 向同一接口发同格式 CNXN（含完整 desktop feature banner、1MB maxdata）也超时；这一轮 pyusb 试验后 Mac adb 对该相机也出现 `usb_write failed e00002ed`，说明端点被我们的原始试验弄进了异常状态，需要拔插重来。
4. Root 验收本身已由 Mac ADB 独立完成（见 CP4 文档 §16）：`uid=0(root)`、cmdline engineering、三服务 active。

初步判断（未证）：不是 packet 字段（Mac pyusb 同样未通），更可能是 Android USB Host 对该 `BULK_ADB` FunctionFS 配置的 bulk 管道/adbd 会话状态问题；需要在相机拔插后的干净端点状态重测，或改用 libusb/JNI、或让相机端先重启 adbd/USB gadget。**CP5A 真机未通过，不能视为完成。**

CP5B（包导入/安装/卸载/回退）未开始。

## 13. 2026-12-02 03:39 CP5A 真机通过（修正记录）

在 §12 的失败基础上，逐项对比 desktop adb 源码（`adb.cpp` `send_connect`、`transport.cpp` `send_packet`、`transport_usb.cpp` `UsbConnection::Write`、AOSP `AdbTest` 示例）后，CP5A 最终真机通过。关键修正 **不是** USB host 问题，而是 ADB 线格式：

1. **`data_check` 是 payload 字节和，不是 CRC32**：AOSP `calculate_apacket_checksum` 对 payload 做逐字节求和；CNXN/AUTH 在协议版本未知前必须用这个和（`A_VERSION_SKIP_CHECKSUM` 之后才为 0）。之前发 CRC32/0 都会被 adbd 判为坏包。
2. **header 与 payload 分开两次 bulk 写**：`transport_usb.cpp` 先写 24B header，再写 payload；合并写会让本机 adbd 端点 stall。
3. **OPEN 的 service 字符串必须 NUL 结尾**：`shell,v2,raw:<cmd>\0` / `shell:<cmd>\0`；不结尾时 handshake 成功但 shell 无输出（表现为 id/cmdline/服务全 unknown）。
4. **不加 ZLP**：每包后再发零长度包会让 adbd 不回应。
5. CNXN 使用 desktop adb 37 同款 banner（286B，包含 `devicetracker_proto_format/devraw/...`）与 1 MiB maxdata；`A_VERSION=0x01000001`。

真机结果（Xiaomi 14 无线 ADB + 相机 `0799FF23` 普通 USB）：

```json
{"ok":true,"serial":"0799FF23","root":true,
 "id":"uid=0(root) gid=0(root) groups=0(root),1004,...,3006",
 "cmdline_ok":true,
 "services":{"dji_system":"active","dji_camera3":"active","adbd":"active"},
 "boot_id":"2879d3a9-bee8-4864-808f-ccda96696173",
 "timings":{"connect_ms":4,"shell_ms":55}}
```

HTTP 200，约 0.12 秒。`/api/prepare` 同时能识别 `adb-ready` / `phase=root_adb`。页面“验证 Root 状态”按钮可用。

代码：`AdbProtocol.kt` 的 `AdbChecksum`、split write、NUL OPEN；`AdbTestFixtures.kt` 支持跨 write 组包；154+ 测试通过。CP5A 完成。
