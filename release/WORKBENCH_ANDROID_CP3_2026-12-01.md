# Action 5 工作台 Android EDL 只读 PoC（CP3，2026-12-02）

日期：2026-12-02  
分支：`feat/workbench-root-flow-20261201`（基线 HEAD `2b2ee82` + 本轮 Android 改动）  
范围：Android App 内原生实现 Qualcomm Sahara + Firehose **只读** EDL PoC，对应跨平台实施计划
`WORKBENCH_CROSS_PLATFORM_IMPLEMENTATION_PLAN_2026-12-01.md` 的 CP3 工作包。

**本回合结论：本地离线实现、单测与 APK 构建完成；本回合没有安装 APK、没有执行任何 adb/设备命令、
没有连接或操作相机、没有写任何分区。真机 9008 只读读取由 lead 验证，本文不声称真机已通过。**
真机验证实验机为 `0799FF23`（相机当前停在 9008），手机为 Xiaomi 14（`3e273ad6` / 无线 ADB
`192.168.31.76:34041`）。

## 1. 目标与验收边界

CP3 验收项（来自实施计划）：

- 只读进 Firehose；
- 能读取 GPT（`printgpt` 语义）；
- 能备份 `devinfo` / `abl_a` / `abl_b` 且 hash 可校验；
- **不写任何分区**。

本工作包实现的完整流程：

1. Kotlin Android USB Host 打开 9008（`0x05C6:0x9008`），执行 Sahara 握手并上传 Firehose loader；
2. 等待设备切到 Firehose（同一连接复用或重新枚举后重新打开），`configure` 确认 UFS；
3. 读取 6 个 LUN 的主 GPT，逐 LUN 校验 header/table CRC；
4. 按 `foundation/prep/edl.py` 的几何规则定位 `devinfo`/`abl_a`/`abl_b`（必须都在 LUN 4）；
5. 每个分区读两次、字节比较一致后才落盘，计算 SHA-256；
6. 发送 `<power value="reset"/>` 让相机退出 9008；
7. 通过 `POST /api/edl/read` 把结果返回给共享前端（前端已有 `#edl-read` 面板）。

明确不做（本工作包边界）：

- 无 `program` / `erase` / `patch` / `write` / `setbootablestoragedrive` 命令，代码里也没有对应 API；
- 不改 `/api/prepare` 的写入/解锁/恢复路径（`edl` capability 仍为 false）；
- 不安装 APK、不操作手机/相机、不碰 USB 相机（由 lead 真机执行）；
- 不改 `workbench/web`、`local-server.mjs`、`workbench/contract.*`、`tests/`、macOS 目录、`dist/web-dist`。

## 2. 实现总览

新增/修改的 Android 侧文件：

```text
workbench/android/app/src/main/java/dev/action5/workbench/
  EdlProtocol.kt          # 纯 Kotlin：Sahara 包、Firehose XML、只读白名单、BulkTransport
  Gpt.kt                  # 纯 Kotlin：GPT 解析/CRC、6 LUN 启动分区几何
  EdlReadSession.kt       # 纯 Kotlin：一次只读会话编排、两次读取校验、落盘、回执
  EdlSerial.kt            # 纯 Kotlin：从 USB product 字符串/序列号提取 8 位 SN
  AndroidEdlReadRunner.kt # Android USB Host：枚举/权限/open/claim/bulkTransfer、Firehose 重连
  MainActivity.kt         # 接线 AndroidEdlReadRunner + APK asset loader
  WorkbenchServer.kt      # POST /api/edl/read、返回 shape、错误映射、单会话互斥
  WorkbenchContract.kt    # capability edlRead=true、路由 /api/edl/read（14 capability / 21 路由）
  UsbMonitor.kt           # requestAccess()/hasRequestedAccess() 供 EDL 使用
  UsbClassifier.kt        # 9008 提示词改为“可只读读取，不会写入”
```

分层原则：**所有协议逻辑都在无 Android import 的纯 Kotlin 文件里**，可以在 JVM 上跑完整虚拟
设备（Sahara + Firehose）测试；Android 层只负责枚举 USB、claim interface、`bulkTransfer` 和
asset loader。协议语义以硬件验证过的 `foundation/prep/edl.py` 为准，参考实现为
`edlclient`（sahara.py / firehose.py / sahara_defs.py / usblib.py）。

## 3. 协议流程（与真机验证基准一致）

### 3.1 Sahara 握手

USB：VID `0x05C6`、PID `0x9008`，bulk IN/OUT，超时单位 ms。

1. 读 48 字节 `HELLO_REQ`：校验 `cmd=0x1`、`len=48`，取 `version`（偏移 8）、
   `version_supported`（12）、`mode`（20）。首个 HELLO 最多等 5 s，失败重试一次（间隔 500 ms）。
2. 发 `HELLO_RSP`（12×u32）：`cmd=0x2, len=0x30, version=<设备版本>, min=1,
   max_cmd_len=0, mode=3(COMMAND), 1..6`。
3. 读响应，要求 `0xB (CMD_READY)`；若收到 `0x4 (END_TRANSFER)` 则按 `status_t` 名称报错。
4. 读序列号：发 `EXECUTE_REQ(0xD, len=12, client_cmd=1)` → 读 `EXECUTE_RSP(0xE, len=12,
   client_cmd, data_len)` → 发 `EXECUTE_DATA(0xF, len=12, client_cmd=1)` → 读 `data_len`
   字节（小端 u32，取低 32 位）。
   - 若 USB product 字符串含 `SN:` 8 位十六进制（9008 形态
     `QUSB_BULK_CID:0411_SN:0799FF23`，普通 USB 形态 `OsmoAction5pro_SN:0799FF23`），
     与 Sahara SN 比较，**不一致立即 abort**；USB 侧不可得时跳过比较并在日志/结果中记录。
   - API 返回的 `sahara.serial` 为 8 位大写十六进制（如 `0799FF23`）。
5. 读第二个 `HELLO_REQ`（最多 5 s）。第二次 HELLO 必须存在，否则中止。
6. 发 `HELLO_RSP(mode=0 IMAGE_TX_PENDING, version=2, min=1, max_cmd_len=0)`，进入 loader 上传。

### 3.2 Firehose loader 上传

- 循环读 Sahara 包：
  - `READ_DATA(0x3, 20B)` 或 `64BIT_MEMORY_READ_DATA(0x12, 32B)`：按 `image_id/data_offset/
    data_len` 从 loader 字节流切片；越过 loader 末尾的字节按 `0xFF` 填充（与 edlclient 一致）；
    用 bulk OUT 分块（每块 ≤16 KiB）写回。
  - 上传阶段收到重复 HELLO 时重新回 `IMAGE_TX_PENDING`（防御性，兼容多阶段 loader）。
  - `END_TRANSFER(0x4, 16B)`：`status==0` 才成功；否则 `SAHARA_NAK_*` 名称报错（错误表见
    `Sahara.statusName`）。
- 成功：发 `DONE_REQ(0x5, len=8)`，读 `DONE_RSP(0x6, len=12)`，sleep 300 ms 后进入 Firehose。
- 只有这一段会把 loader 字节发到设备；这是 Sahara programmer 上传，**不是分区写入**。

### 3.3 Firehose 连接与重新枚举

- 若 loader 上传后 `UsbManager.deviceList` 仍能看到同一个 `UsbDevice`（同一 `deviceId`），
  复用原连接（多数桌面/Gadget 行为）。
- 若设备重新枚举（旧 deviceId 消失），关闭旧连接，最多 15 s 轮询 9008：
  - 新设备尚未授权时调用 `UsbMonitor.requestAccess()` 请求系统弹窗；若系统已自动申请过
    （`hasRequestedAccess`）则不重复弹；
  - 授权后 `openDevice`、claim interface；
  - 15 s 内仍失败：若一直有设备但未授权 → `edl_usb_permission`；否则 → `edl_read_failed`。
- 重新枚举后的首次打开最多 15 s，日志输出 `EDL: 9008 设备重新枚举…`。

### 3.4 Firehose 启动信息与 configure

1. 先 drain 启动 XML：600 ms 超时连续读，直到无数据（最多 30 次），把 `<log>` 写日志。
2. 发（与 `edl.py`/edlclient 完全一致的属性顺序）：

```xml
<?xml version="1.0" ?><data><configure MemoryName="UFS" Verbose="0" AlwaysValidate="0"
 MaxDigestTableSizeInBytes="2048" MaxPayloadSizeToTargetInBytes="1048576"
 ZLPAwareHost="1" SkipStorageInit="0" SkipWrite="0"/></data>
```

3. 读 `<response .../>`，要求 `MemoryName` 为 `UFS`（大小写不敏感）；解析
   `MaxPayloadSizeToTargetInBytes`，必须在 `(0, 16 MiB]`；否则报错。
4. `configure` 最多重试 4 次、间隔 1.5 s（与 `edl.py` 一致；部分 loader 初始化慢）。

### 3.5 读取（raw mode）

```xml
<?xml version="1.0" ?><data><read SECTOR_SIZE_IN_BYTES="4096" num_partition_sectors="N"
 physical_partition_number="LUN" start_sector="S"/></data>
```

1. 读 XML 响应，要求 `rawmode="true"`；随后把 ACK 之后可能残留的字节当作原始数据前缀
   （比 Python 基准更宽容，适配 Android bulk 分块差异）。
2. 循环 bulk IN 读取，直到收到正好 `N*4096` 字节；空包视为 ZLP，连续 >8 次空包报“无进展”。
3. 最后再读一个 XML 响应，要求 `value=ACK` 且不再处于 `rawmode=true`。
4. 读取期间 `resetAllowed=false`，禁止插入 `power reset` 造成字节流错位。

### 3.6 结束/reset

- 成功路径最后发 `<?xml version="1.0" ?><data><power value="reset"/></data>` 并读 ACK；
  失败不算读取失败：返回 `reset:false` 并记录日志。
- 读取过程中失败且 `resetAllowed` 时，best-effort 发一次 reset，尽量不让相机停在 9008；
  reset 失败只记录。
- 任何失败路径都**不会**写分区；最坏情况是相机停留在 9008 loader，需要重新插拔/重新进入 9008。

## 4. Android USB Host 细节

- 打开：`UsbManager.openDevice` → 遍历接口；优先 interface 0，否则第一个同时有 bulk IN/OUT 的接口；
  `claimInterface(iface, true)`。
- `BulkTransport` 语义：写成功返回 true（短写继续写剩余字节），读返回收到的字节；
  超时/ZLP/错误统一返回空数组（Android `bulkTransfer` 对超时和失败都给负数，无法区分）。
- 每次 `bulkTransfer` 上限 16 KiB（USBFS URB 上限）；loader 大块、原始读大块都在协议层循环。
- 超时：Sahara 读 1.5 s（首/次 HELLO 5 s）、Sahara 写 5 s、Firehose 写 2 s、Firehose 读 2 s、
  原始读 2.5 s、reset 走 Firehose 读 2 s。
- 权限：
  - 初始点击时若无权限：请求一次系统弹窗并返回 `409 edl_usb_permission`（可读提示“请先在系统
    弹窗允许访问 USB 设备后重试”），不会卡住 HTTP；
  - loader 上传后重新枚举需要再次授权时：轮询等待用户点“允许”（最多 15 s），成功后继续同一会话；
  - `UsbMonitor` 原有的 5 s 轮询权限申请与去重继续保留。

## 5. 只读安全边界（核心）

1. **代码路径里没有写命令**：`FirehoseSession` 只暴露 `configure/read/reset` 三个方法；
   `FirehoseXml` 只构造 `configure`、`read`、`power reset` 三种 XML。
2. **发送前白名单**：`ReadOnlyFirehoseGuard.assertAllowed`（`EdlProtocol.kt`）在
   `FirehoseSession.sendCommand()` 内、每次 USB 写入**之前**执行：
   - 允许标签：`data`、`configure`、`read`、`power`；
   - 显式拒绝：`program`、`erase`、`patch`、`write`、`setbootablestoragedrive`、`ufs`、`sparse`；
   - 任何不在白名单的标签、空命令、含 `program` 的命令直接抛 `EdlException`，字节不会进入 USB。
3. **reset 保护**：原始读取期间 `resetAllowed=false`，不允许 reset；读取结束后恢复。
4. **测试兜底**：
   - `EdlProtocolTest` 验证白名单拒绝 program/erase/patch/write/setbootablestoragedrive/ufs；
   - 虚拟完整会话测试断言所有 Firehose 写入都通过白名单，且数量恰为
     `configure ×1 + read ×12 + power ×1`，不含 `program`；
   - 两次读取不一致时不落盘、不发写命令，只报错并尝试 reset。
5. loader 是 Qualcomm 签名的 programmer，Sahara 上传它只是让设备进入 Firehose；整个 CP3 的
   Firehose 命令集合里没有写操作。

## 6. GPT 几何与校验

读取主 GPT 的 LUN/扇区数（硬件验证值，来自 `foundation/prep/edl.py`）：

| LUN | 读取扇区数 | 字节数 |
|---|---|---|
| 0 | 3 | 12288 |
| 1 | 3 | 12288 |
| 2 | 3 | 12288 |
| 3 | 3 | 12288 |
| 4 | 5 | 20480（header + 跨扇区 entry table） |
| 5 | 3 | 12288 |

`Gpt.parse` 校验（与 `edl.py` 的 `gpt_partitions` 逐条对齐）：

- 数据至少 2 扇区；header 在 sector 1，magic `EFI PART`；
- `header_size`（偏移 12）∈ [92, 4096]，header CRC32（CRC 字段置零计算）；
- entry table：`entries_offset`（72）、`entry_count`（80）、`entry_width`（84）、`table_crc`（88）；
  `width ≥ 128`、`width % 8 == 0`、`0 < count ≤ 1024`，表长度不越界，表 CRC32 校验；
- 空 entry（前 16 字节全 0）跳过；名称 UTF-16LE（偏移 56..127，截到 NUL）；
- `first > last` 或同一 LUN 名称重复 → 报错。

`Gpt.bootGeometry`：

- 6 个 GPT 合并找 `devinfo`（1 扇区）、`abl_a`（256）、`abl_b`（256）；
- 每个必须恰好出现一次、必须在 LUN 4、扇区数必须等于预期；缺失/重复/位置错/几何错 → 报错；
- 真实相机预期几何（来自社区/历史记录，真机以本次读取为准）：

| 分区 | LUN | first sector | sectors | bytes |
|---|---|---|---|---|
| devinfo | 4 | 239752 | 1 | 4096 |
| abl_a | 4 | 66566 | 256 | 1048576 |
| abl_b | 4 | 190279 | 256 | 1048576 |

API 的 `gpt.partitions` 是 6 个 GPT 的合并展示 map（name → {lun, first, sectors}），
跨 LUN 重名时保留最低 LUN 的第一个（启动分区重复由 `bootGeometry` 单独严格判错）。

## 7. 备份与落盘

- 目录：`getExternalFilesDir(null)/edl-backups/edl-read-<UTC yyyyMMdd-HHmmss>/`
  （同秒重名自动追加 `-2`…；无需存储权限）。真机路径形如
  `/storage/emulated/0/Android/data/dev.action5.workbench/files/edl-backups/edl-read-20261202-010203/`。
- 文件：
  - `gpt_main0.bin` … `gpt_main5.bin`（6 个 LUN 的主 GPT 原始字节）；
  - `devinfo.bin`（4096 B）、`abl_a.bin`（1 MiB）、`abl_b.bin`（1 MiB）；
  - `receipt.json`（schema 1、mode `edl-read`、sahara/configure/gpt/geometry/partitions/
    reset/stages/ok/error；每个阶段都会更新，便于失败后取证）。
- 每个启动分区**读两次、字节比较一致后才写文件**；SHA-256 为落盘字节的十六进制摘要。
- 结果 JSON 的 `partitions[].sha256` 与文件 SHA-256 相同，可用 `sha256sum` 独立复核。

## 8. HTTP API

路由：`POST /api/edl/read`（`workbench/contract.json` 的 `edlRead` capability，Android 运行时表
置为 true；`mutating:false`）。请求体允许为空或 `{}`；其它非 JSON 对象 → `400 operation_failed`。
同一时刻只允许一个只读会话（`edlReadBusy`），并发点击返回 `409 operation_busy`。

成功响应（前端已按此渲染）：

```json
{
  "ok": true,
  "session": "edl-read-20261202-010203",
  "sahara": {"serial": "0799FF23", "version": 2},
  "configure": {"MemoryName": "UFS", "MaxPayloadSizeToTargetInBytes": "1048576"},
  "directory": "/storage/emulated/0/Android/data/dev.action5.workbench/files/edl-backups/edl-read-20261202-010203",
  "gpt": {
    "luns": 6,
    "partitions": {
      "devinfo": {"lun": 4, "first": 239752, "sectors": 1},
      "abl_a": {"lun": 4, "first": 66566, "sectors": 256},
      "abl_b": {"lun": 4, "first": 190279, "sectors": 256}
    }
  },
  "partitions": [
    {"name": "devinfo", "lun": 4, "first": 239752, "sectors": 1, "bytes": 4096, "sha256": "…"},
    {"name": "abl_a", "lun": 4, "first": 66566, "sectors": 256, "bytes": 1048576, "sha256": "…"},
    {"name": "abl_b", "lun": 4, "first": 190279, "sectors": 256, "bytes": 1048576, "sha256": "…"}
  ],
  "reset": true
}
```

失败响应使用共享合约错误形状：

```json
{"error": "可读错误信息", "code": "edl_read_failed", "contract_version": 1}
```

| HTTP | code | 触发条件 |
|---|---|---|
| 400 | `edl_read_failed` | Sahara/Firehose/GPT/两次读取/落盘等协议或会话失败 |
| 400 | `operation_failed` | 请求体不是 JSON 对象 |
| 403 | `invalid_session` | 缺少/过期 `x-a5-session`（沿用共享逻辑） |
| 404 | `route_unavailable` / `capability_unavailable` | 路由/能力不可用（仅防御；Android 已开启） |
| 409 | `edl_usb_permission` | 9008 已连接但未授权（初始或重新枚举后授权失败） |
| 409 | `edl_not_ready` | 未检测到 9008（或停在 900e/多台） |
| 409 | `operation_busy` | 已有只读 EDL 会话运行中 |

## 9. 日志与进度

- logcat tag：`Action5Workbench`（与 CP2 相同）。
- 阶段示例（`EdlReadSession` 每阶段带秒级耗时）：
  `sahara-start`、`sahara-loader-uploaded`、`firehose-transport-wait`、`firehose-startup-drained`、
  `firehose-configured`、`gpt-read-start/ok`（×6）、`geometry-validated`、
  `backup-read-first/second`、`backup-verified`（×3）、`reset-requested`/`reset-failed`、
  `failed`/完成日志。
- loader 分段上传每 16 段输出一次进度；`receipt.json` 的 `stages` 与 logcat 同源。
- `MainActivity` 仍输出 `A5_WORKBENCH_URL=http://127.0.0.1:<port>/`，供 `adb forward` 联调。

## 10. Capability / 路由表更新

- `WorkbenchContract.CAPABILITIES`：新增 `edlRead = true`；`edl` 保持 false；写入类 capability
  全部 false（flash/adb/package*/nativeExtension）。
- `WorkbenchContract.ROUTES`：新增 `POST /api/edl/read`，`requires=["edlRead"]`，位置与
  `contract.json` 一致（`prepare/route` 之后、`plan` 之前）。
- 数量：14 capability / 21 路由，与 `workbench/contract.json` 对齐。
- **contract.json 的平台默认值**：共享文件里 macOS/Linux/Android 的 `edlRead` 仍为 false
  （该文件由 lead 维护，本工作包不改）。Android 只在运行时 Kotlin 表把 `edlRead` 置 true；
  `WorkbenchContractTest` 仅对这一项允许“Android 运行时覆盖”，其余 capability 仍做严格漂移校验。
  后续（CP4/CP6）若要正式把 Android `edlRead` 写进 contract.json，只需把该平台值改为 true，
  测试无需再改。

## 11. Firehose loader 来源、许可与发布风险

| 项 | 值 |
|---|---|
| 本地文件 | `/Users/raven/Library/Application Support/Action5 Workbench/Images/RedMagicCommon_8Gen2_devprg` |
| 大小 | 1,768,340 bytes |
| SHA-256 | `b85fb0e651f88f12e3c9b7b56c0f7229449c410f87fc20c6bc35698516383297` |
| 类型 | Qualcomm 签名的 Firehose programmer（RedMagic 8 Gen2 / SM8550 通用 devprg；A5 真机历史验证可进 Firehose） |

构建脚本 `workbench/android/build.sh`：

- 优先 `A5_EDL_LOADER`，否则复制上述默认路径到
  `app/src/main/assets/edl/RedMagicCommon_8Gen2_devprg`；
- loader 不存在时**只告警不失败**，APK 仍可构建；此时 `/api/edl/read` 返回可读的
  “应用内没有 Firehose loader”错误；
- 构建输出 loader 来源/大小/SHA-256；APK assets 自检报告 loader 是否存在并核对 APK 内 hash。
- `app/src/main/assets/edl/` 已加入 `workbench/android/.gitignore`，**loader 不提交 git**。

**许可/分发风险（必须在 CP6 前解决）**：该文件是 Qualcomm/设备厂商签名的专有 programmer，
本 CP3 仅作本地 PoC/研究用途，**不得随公开发行包分发**，也不应进入开源仓库。CP6 必须改为
“用户自备/导入 loader”（SAF 文件选择或设置项），构建脚本在公开构建中不得自动打包该文件；
本文档与发布检查清单要明确这一限制。

## 12. 构建与测试结果（本回合）

环境与 CP2 相同（JDK 21 / android-36 / build-tools 35.0.0 / Gradle 8.13 / 离线依赖缓存）。

```bash
cd workbench/android
./build.sh            # 离线：先 79 个 JVM 测试，再 assembleDebug，最后打包/aapt/assets 自检
```

执行结果（退出码均为 0；APK 数字取自 `rm -rf app/build` 后的 clean 构建）：

| 项 | 值 |
|---|---|
| JVM 测试 | **79 个，0 failures / 0 errors** |
| 单测明细 | `EdlProtocolTest` 26、`GptTest` 15、`EdlReadSessionTest` 5、`WorkbenchServerTest` 15、`UsbClassifierTest` 9、`JsonTest` 5、`WorkbenchContractTest` 4 |
| APK | `dist/android/Action5Workbench-2026-12-01-cp3.apk` |
| 大小 | 1,808,632 bytes（1766 KiB） |
| SHA-256 | `230e791a4e5aabe234bfee3de696fee958f03172e619a4f1142a338da8713922` |
| 可复现性 | clean 构建（`rm -rf app/build`）连续两次 + clean 后增量构建均得到同一 SHA-256 |

说明：如果在“有 loader / 无 loader”之间来回构建，AGP 的增量 asset 合并可能保留上一次的
中间状态，产生与 clean 构建不同的 APK 哈希；交接/发布前请先 `rm -rf app/build` 再 `./build.sh`。
本表数字即 clean 构建产物。
| 签名 | Android Debug（`CN=Android Debug`，证书 SHA-256 `c6136fea…`；非发布签名） |
| APK 内 loader 压缩 | 1,768,340 B → deflate 816,456 B（APK 总大小约一半来自 loader） |
| APK 内 loader | 是，`assets/edl/RedMagicCommon_8Gen2_devprg`，hash `b85fb0e6…`（与源文件一致） |
| APK 内前端 | `assets/web/{index.html,app.js,style.css,manifest.json}`，`web_dist_sha256=6465d876…`；`app.js` 含 `edl/read`、`index.html` 含 `edl-read` |
| dex | `classes3.dex` 含 `AndroidEdlReadRunner/EdlReadSession/FirehoseSession/SaharaSession/Gpt/ReadOnlyFirehoseGuard/WorkbenchServer`；无 Gson/JUnit/测试类残留 |
| aapt badging | `package=dev.action5.workbench`、`versionCode=20261201`、`versionName=2026-12-01`、`sdkVersion=26`、`targetSdkVersion=35`、`launchable-activity=.MainActivity` |

新增测试覆盖点：

- Sahara：HELLO 48B 解析/拒绝错误 cmd/len、HELLO_RSP 12×u32、EXECUTE 三包、READ_DATA
  32/64 位、END_TRANSFER/status 名称、DONE、序列号解析（QUSB/普通/lowercase/占位符）、
  虚拟 9008 完整握手 + loader 上传 + 序列号不一致 abort；
- Firehose：configure/read/reset XML 精确匹配、ACK 分片组装、NAK + log、非 UFS 拒绝、
  raw read 精确字节 + ZLP、缺少 rawmode 拒绝、reset 保护；
- GPT：合法合成 GPT（含 header/table CRC）、跨扇区 entry table、magic/header CRC/table CRC/
  header size/entry 维度/重复名/倒置区间/UTF-16LE 名称、bootGeometry 缺失/错 LUN/重复/错扇区数；
- 只读：白名单接受 3 类命令，拒绝 program/erase/patch/write/setbootablestoragedrive/ufs/空命令；
- 端到端（JVM 虚拟设备）：完整只读会话的 6 GPT + 3 分区两次读取 + SHA-256 + 文件/回执 +
  reset；第二次读取不一致不落盘；reset 失败不失败读取；Firehose 重连失败可读错误；
- HTTP：`/api/edl/read` 成功 shape、409/400 错误映射、合法/非法 body、无 runner 的
  capability_unavailable、runner 抛异常的错误形状、14 capability 表漂移。

**本次构建只构建，不执行 `adb install`**；APK 真机安装与 `/api/edl/read` 由 lead 执行。

## 13. 真机验证步骤（交给 lead）

前置条件：Xiaomi 14 已通过无线 ADB 连接；相机 `0799FF23` 已在 9008 并通过 USB-C 接到手机；
相机保持在 9008（不要中途拔线）；工作台 App 在前台（本版本无前台服务）。

```bash
export ANDROID_HOME=/Users/raven/dev/FG2508WB-connect/research/private/tools/runtime/android-sdk
ADB="$ANDROID_HOME/platform-tools/adb"
SERIAL=192.168.31.76:34041

"$ADB" connect "$SERIAL"

# 1. 安装 CP3 APK（调试签名；已有 CP2 可直接 -r 覆盖；不要清数据）
"$ADB" -s "$SERIAL" install -r --user 0 \
  /Users/raven/dev/action5_enhance/dist/android/Action5Workbench-2026-12-01-cp3.apk

# 2. 启动 App，读取本次 loopback 端口
"$ADB" -s "$SERIAL" shell am start -n dev.action5.workbench/.MainActivity
"$ADB" -s "$SERIAL" logcat -d -s Action5Workbench:I | grep A5_WORKBENCH_URL | tail -1
PORT=<上一条输出中的端口>

# 3. 端口转发 + 读取页面里的 48 位 session token
"$ADB" -s "$SERIAL" forward tcp:"$PORT" tcp:"$PORT"
TOKEN=$(curl -s "http://127.0.0.1:$PORT/" \
  | grep -o 'name="a5-session" content="[0-9a-f]*"' | grep -o '[0-9a-f]\{48\}')

# 4. 触发只读读取（相机保持 9008；整个读取期间别锁屏/切走）
curl -s -X POST \
  -H "x-a5-session: $TOKEN" -H "content-type: application/json" \
  -d '{}' "http://127.0.0.1:$PORT/api/edl/read" | python3 -m json.tool

# 5. 并行看阶段进度（另开终端）
"$ADB" -s "$SERIAL" logcat -s Action5Workbench:I

# 6. 读取完成后核对备份文件与 hash
"$ADB" -s "$SERIAL" shell ls -l \
  /storage/emulated/0/Android/data/dev.action5.workbench/files/edl-backups/
"$ADB" -s "$SERIAL" shell sha256sum \
  /storage/emulated/0/Android/data/dev.action5.workbench/files/edl-backups/edl-read-*/devinfo.bin
"$ADB" -s "$SERIAL" shell sha256sum \
  /storage/emulated/0/Android/data/dev.action5.workbench/files/edl-backups/edl-read-*/abl_a.bin
```

也可以直接在手机页面操作：9008 连接后页面出现 `#edl-read` 面板 → 点“读取并备份（只读）”→
确认；结果按前端渲染（会话/序列号/每个分区的 LUN/扇区/bytes/SHA-256/保存目录/reset）。

期望结果：

- HTTP 200，`ok:true`、`sahara.serial` 与相机 SN 一致、`configure.MemoryName=UFS`、
  `gpt.luns=6`、3 个分区（geometry 若与历史记录不同，以本次读取为准并把实际值回报）、
  `reset:true`；
- logcat 依次出现 `sahara-loader-uploaded` → `firehose-configured` → 6 个 `gpt-read-ok` →
  `geometry-validated` → 3 段 `backup-verified` → `reset-requested`；
- 目录内有 `gpt_main0..5.bin`、`devinfo.bin`、`abl_a.bin`、`abl_b.bin`、`receipt.json`；
- 相机应退出 9008 并按 reset 行为重新启动；**任何分区都没有被写入**。

失败排查：

| 现象 | 处理 |
|---|---|
| `409 edl_not_ready` | 确认页面 usb_state 是 `edl-9008`；换线/重新进 9008；900e 需重新进 9008 |
| `409 edl_usb_permission` | 系统弹窗点“允许”后再点一次读取；若拒过需重新插拔相机 |
| 卡在 `firehose-transport-wait` 且出现权限弹窗 | loader 上传后重新枚举导致二次授权，点允许，最长等 15 s |
| `400 edl_read_failed` + Firehose NAK/超时 | 记录 logcat 与 receipt.json；相机可能停在 9008 loader，重新插拔/断电重启后再试 |
| 点击后没有 `#edl-read` 面板 | 刷新页面；确认 capability 返回 `edlRead:true` 且 usb_state=edl-9008 |

注意：本回合的代码**没有**在真机上执行过；如果真机需要多次授权/重新枚举、或者 Android 的
`bulkTransfer` 分块/超时与预期不同，以 lead 的现场日志为准，必要时回到本文件 §14 调参。

## 14. 未验证项与已知风险

硬件/系统相关（需真机验证）：

- Android USB Host 在 9008 下的接口选择/claim 是否稳定（interface 0 或第一个 bulk 接口）；
- Sahara 首/次 HELLO 时序、1.5/5 s 超时、loader 1.77 MB 分块上传在手机 USB Host 上的稳定性；
- loader 上传后设备是“复用同一连接”还是“重新枚举”，以及重连后 Firehose startup XML 是否丢失；
- 重新枚举后的二次 USB 授权弹窗与 15 s 等待是否足够；
- Firehose `read` 的 16 KiB bulk 分块、ZLP 计数、最终 ACK 解析在真机上的表现；
- GPT 几何是否与历史记录完全一致（`devinfo=239752/1`、`abl_a=66566/256`、`abl_b=190279/256`）；
- 备份目录可写性、`receipt.json`/`*.bin` 可通过 adb pull 校验；
- reset 是否真的让相机退出 9008（成功 ACK ≠ 相机完全重启，需现场观察）。

已知风险：

- **loader 许可**：专有签名 programmer，只能本地 PoC 使用，绝不随公开发行包分发（§11）。
- **无前台服务**：EDL 会话在 HTTP 线程中运行，App 退后台可能被系统回收；本工作包用
  `FLAG_KEEP_SCREEN_ON` 保持前台，CP4/CP5 前应补最小前台服务（通知 + `startForeground`）。
- **失败可能留在 9008**：loader 上传后若重连/授权失败或会话中断，相机可能停在 Firehose
  loader；不会写分区，但需要重新插拔/重新进 9008 才能恢复。
- **reset 失败**：读取结果仍返回成功但 `reset:false`；相机可能停在 9008。
- **只读保护是双重但不是形式化证明**：Kotlin 层没有写命令 API + 运行时白名单 + 单测；
  CP4 引入写路径时必须复用同一套白名单思路但显式区分读写命令，不能直接放开。
- **contract.json 漂移**：Android 运行时 `edlRead=true`、`contract.json` 仍 false（本工作包
  不改共享文件）；需要 lead 决定何时把该平台值写入共享合约。
- **APK 内 loader 使 APK 增大约 0.8 MB（deflate 后；原始 1.77 MB）**；公开构建必须移除/改为导入。

## 15. 文件清单

| 路径 | 说明 |
|---|---|
| `workbench/android/app/src/main/java/dev/action5/workbench/EdlProtocol.kt` | Sahara 包/Firehose XML/响应解析/BulkChannel/只读白名单（纯 Kotlin） |
| `workbench/android/app/src/main/java/dev/action5/workbench/Gpt.kt` | GPT CRC/分区解析/启动分区几何（纯 Kotlin） |
| `workbench/android/app/src/main/java/dev/action5/workbench/EdlReadSession.kt` | 只读会话编排、两次读取校验、落盘/回执、结果模型（纯 Kotlin） |
| `workbench/android/app/src/main/java/dev/action5/workbench/EdlSerial.kt` | USB product/序列号 → 8 位 SN |
| `workbench/android/app/src/main/java/dev/action5/workbench/AndroidEdlReadRunner.kt` | Android USB Host：枚举/权限/open/claim/bulkTransfer/Reconnect/asset loader |
| `workbench/android/app/src/main/java/dev/action5/workbench/MainActivity.kt` | 接线 runner、loader asset 读取 |
| `workbench/android/app/src/main/java/dev/action5/workbench/WorkbenchServer.kt` | `POST /api/edl/read`、返回 shape、409/400、互斥 |
| `workbench/android/app/src/main/java/dev/action5/workbench/WorkbenchContract.kt` | 14 capability / 21 路由（edlRead=true） |
| `workbench/android/app/src/main/java/dev/action5/workbench/UsbMonitor.kt` | `requestAccess`/`hasRequestedAccess` |
| `workbench/android/app/src/main/java/dev/action5/workbench/UsbClassifier.kt` | 9008 提示词更新 |
| `workbench/android/app/src/test/java/dev/action5/workbench/EdlProtocolTest.kt` | 26 个 Sahara/Firehose/白名单/SN 测试 |
| `workbench/android/app/src/test/java/dev/action5/workbench/GptTest.kt` | 15 个 GPT/几何测试 |
| `workbench/android/app/src/test/java/dev/action5/workbench/EdlReadSessionTest.kt` | 5 个虚拟设备端到端测试 |
| `workbench/android/app/src/test/java/dev/action5/workbench/TestFixtures.kt` | 合成 GPT、虚拟 Sahara/Firehose、脚本 transport |
| `workbench/android/app/src/test/java/dev/action5/workbench/WorkbenchContractTest.kt` | 14 capability/21 路由漂移 + edlRead Android 覆盖 |
| `workbench/android/app/src/test/java/dev/action5/workbench/WorkbenchServerTest.kt` | 15 个 loopback HTTP 测试（含 edl/read shape/错误） |
| `workbench/android/build.sh` | loader 复制/告警、cp3 APK、79 测试统计、aapt/assets/loader 检查 |
| `workbench/android/.gitignore` | 忽略 `assets/edl/`（loader 不提交） |
| `dist/android/Action5Workbench-2026-12-01-cp3.apk` | 本地构建产物（gitignored） |
| `release/WORKBENCH_ANDROID_CP3_2026-12-01.md` | 本文件 |

## 16. 2026-12-02 01:24 真机验收：Android 只读 EDL 成功

相机 `0799FF23` 停 9008（VID 05C6 / PID 9008，`QUSB_BULK_CID:0437_SN:0799FF23`），Xiaomi 14 通过无线 ADB（`192.168.31.76:34041`）运行 CP3 APK。`adb forward` 后 `POST /api/edl/read`：

- HTTP **200**，耗时 **约 2.56 秒**；
- `sahara.serial=0799FF23`、`version=3`；
- `configure` 返回 `MemoryName=UFS`、`MaxPayloadSizeToTargetInBytes=1048576`；
- 读取 6 个 LUN 的主 GPT（`gpt.luns=6`），解析出完整分区表（含 `abl_a` LUN4 first=66566 sectors=256、`abl_b` LUN4 first=190279 sectors=256、`devinfo` LUN4 first=239752 sectors=1）；
- devinfo / abl_a / abl_b 均两次读取并比较一致，落盘目录：
  `/storage/emulated/0/Android/data/dev.action5.workbench/files/edl-backups/edl-read-20261201-172430/`
- `reset=true`。相机随后从 App 状态里消失（仍受深刷线保持；拔线即可回正常启动）。

设备端 `sha256sum` 与已知原厂 stock 值完全一致：

```text
devinfo  143869c499a7e878fbeab756e9c53074195770cc41d6d0d10e45c043141389a3  (4096 B)
abl_a    c7e1b5c33a4ef860e5f8085cba5340694c93f1a56b79b25a667a5a1a296cb469  (1048576 B)
abl_b    c7e1b5c33a4ef860e5f8085cba5340694c93f1a56b79b25a667a5a1a296cb469  (1048576 B)
```

这同时反证了读取路径是真实的 UFS 数据，而非解析占位。回执与两份样本已拉回本机：
`dist/android/cp3-edl-read-20261201-172430/{receipt.json,abl_a.bin,devinfo.bin}`（gitignored）。

### 真机上发现并修复的两个协议问题

1. **Sahara 第二次 HELLO**：硬件在第一次 HELLO 后不回第二 HELLO；加 HWID/PK 读取反而被设备以 END_TRANSFER 拒绝。改为**标准直传**：首次 HELLO 若 `mode=IMAGE_TX_PENDING` 直接回 HELLO_RSP 并上传 loader，身份安全由 USB 描述符 SN（`0799FF23`）校验；命令模式身份读取仅对非 0 mode 保留。
2. **Firehose ZLP**：loader 在 `<read>` 的 `rawmode=true` ACK 后先发 USB ZLP，代码把空包当超时；改为连续 ZLP 计数（>32 才失败），首个 ZLP 后继续读。修复后 GPT/分区读取全部通过。

### UI

页面在 9008 时显示“读取并备份（只读）”按钮；点击弹确认框（写明只读、不写分区），成功后顶部显示“只读读取完成；备份已保存到手机；未写入任何分区。”。相机断开后结果卡仍保留（本次验收截图在 `dist/android/cp3-*.png`，gitignored）。

### 最终产物

- APK：`dist/android/Action5Workbench-2026-12-01-cp3.apk`，1,908,990 bytes，SHA-256 `38f806d71f2a2b849f00231795d89f7df56667732c5aa8b4fde8d4b0f704e021`（最后一次仅调整“读取结果在相机断开后仍显示”的前端；后端协议与真机验证版本一致）。
- 共享 `web-dist`：`f2b503f18581dd489af9112a267f417e1a8bcac492d9ce758c79b36169a602a3`。
- 只读保护未变：Firehose 白名单仅 `configure/read/power`，任何 `program/erase/patch/write/...` 在发送前被拒绝；本次真机日志中 Firehose 命令只有 configure + 14 次 read + power reset。
