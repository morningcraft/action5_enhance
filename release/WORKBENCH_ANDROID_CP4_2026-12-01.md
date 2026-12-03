# Action 5 工作台 Android EDL 写入/二次 Root（CP4，2026-12-02）

日期：2026-12-02  
分支：`feat/workbench-root-flow-20261201`（基线 HEAD `d5861b7` + 本轮 Android 改动）  
范围：Android App 内原生实现 Qualcomm Sahara + Firehose **写入** EDL 会话（minimal-unlock
`devinfo` + 候选工程 ABL 两槽），对应跨平台实施计划
`WORKBENCH_CROSS_PLATFORM_IMPLEMENTATION_PLAN_2026-12-01.md` 的 CP4 工作包。

**本回合结论：本地离线实现、111 项 JVM 测试与 APK 构建完成；本回合没有安装 APK、没有执行任何
adb/设备命令、没有连接或操作相机、没有写任何分区。真机 9008 写入由 lead 验证，本文不声称真机已
通过。** 真机写入后“Root 启动/cmdline/服务”验收由 lead 用 Mac ADB 或 CP5 完成（CP4 只做写入
部分）。

## 1. 目标与验收边界

CP4 验收项（来自实施计划）：

- Android 原生 EDL 写入（`program`）；
- D1 `devinfo`（magic `ANDROID-BOOT!`，只改 `0x10`/`0x18` 两个解锁字节）；
- 候选 ABL 写入 `abl_a`/`abl_b` 中与候选不同的槽（相同的槽跳过）；
- 每次写入后回读校验；失败回滚；成功后 `reset`；
- 同一套共享前端（lead 已有 `#edl-write` 面板与 `POST /api/edl/write` 调用）；
- 本回合验收：`assembleDebug` + JVM 测试通过；APK 交 lead 真机写入。

明确不做（本工作包边界）：

- 不安装 APK、不操作手机/相机、不碰 USB 相机（由 lead 真机执行）；
- 不改 `workbench/web`、`local-server.mjs`、`workbench/contract.*`、根 `tests/`、macOS 目录、
  `dist/web-dist`；共享前端与合约由 lead 维护；
- 不实现 Root 后的启动/cmdline/服务验收（lead 用 Mac ADB 或 CP5）；
- 不实现“从 App 回退到原厂”的恢复路由（CP4 只做写入；原厂恢复仍走 macOS 工作台/既有
  `foundation/prep` 路线，见 §12）；
- 不写 userdata，不使用 `erase`/`patch`/`write`/`setbootablestoragedrive` 等命令。

## 2. 实现总览

新增/修改的 Android 侧文件（全部在 `workbench/android/**`）：

```text
workbench/android/app/src/main/java/dev/action5/workbench/
  EdlProtocol.kt          # 修改：FirehoseSession 可注入 guard、protected 原语；只读默认不变
  EdlWriteProtocol.kt     # 新增：FirehoseWriteGuard / program XML / FirehoseWriteSession（唯一 program 入口）
  EdlWriteSession.kt      # 新增：写入编排（备份→D1→自检→devinfo→ABL→回读→回滚→reset→回执）
  AndroidEdlWriteRunner.kt# 新增：Android USB Host 写入 runner（枚举/权限/SN 校验/open/bulkTransfer/重连）
  MainActivity.kt         # 修改：接线写入 runner + 候选 ABL asset
  WorkbenchServer.kt      # 修改：POST /api/edl/write、参数/状态校验、与 read 共用 EDL 锁
  WorkbenchContract.kt    # 修改：edlWrite=true、路由 /api/edl/write（15 capability / 22 路由）
  UsbClassifier.kt        # 修改：9008 状态提示改为“可只读备份，也可显式写入解锁”
workbench/android/app/src/test/java/dev/action5/workbench/
  TestFixtures.kt         # 修改：虚拟 Firehose 支持 program/data/ZLP/NAK/故障注入
  EdlWriteProtocolTest.kt # 新增：17 项 guard/XML/program/D1/ABL plan 测试
  EdlWriteSessionTest.kt  # 新增：10 项虚拟设备完整写入/回滚/材料/几何测试
  WorkbenchServerTest.kt  # 修改：新增 5 项 /api/edl/write HTTP 测试（15→20）
  WorkbenchContractTest.kt# 修改：edlWrite Android 运行时覆盖
workbench/android/build.sh      # 修改：候选 ABL 复制/告警、cp4 APK、资产自检
workbench/android/.gitignore    # 修改：显式忽略候选 ABL（assets/edl/ 目录已忽略）
```

分层原则与 CP3 相同：**协议/编排/守卫/回滚全部是无 Android import 的纯 Kotlin**，可在 JVM 上跑
完整虚拟设备；Android 层只负责 USB Host 与 asset 读取。写入语义逐条对齐硬件验证过的
`foundation/prep/edl.py`（`_minimal_unlock_devinfo`、`self_test`、`write_verified`、`plan_abl`、
`run_unlock`）。

## 3. 写入流程（严格照 `run_unlock` minimal-unlock 路线）

单次会话、单条 USB 通道，顺序固定；任何一步失败都进入 §6 回滚/中止：

1. **材料校验（尚未接触设备）**
   - loader 非空；
   - 候选 ABL 必须正好 1,048,576 字节，且 SHA-256 等于
     `b5c0cebac4b685184f04387e462776d74bdabcc37e5d4793cf1f3ff1f1280734`（[`EdlWriteMaterial`]，
     与 build.sh 打包的本地候选一致）。不一致 → `edl_material_missing`，不打开 9008、不建回执目录。
2. **Sahara 直传**：复用 CP3 已真机验证的 `SaharaSession`（9008 `05C6:9008` → HELLO →
   loader 上传 → Firehose）。192.168.31.76 手机侧无线 ADB 与相机 USB 的连接/权限/重连逻辑与
   CP3 相同（loader 上传后要么复用连接，要么 15 s 内重新枚举并二次授权）。
3. **Firehose `configure`**：必须确认 `MemoryName=UFS`；`MaxPayloadSizeToTargetInBytes` 作为
   program 分批大小（真机 CP3 返回 `1048576`）。
4. **读 6 个 LUN 主 GPT**，逐 LUN 校验 header/table CRC，`boot_geometry` 要求
   `devinfo`(1 扇区)、`abl_a`(256)、`abl_b`(256) **都在 LUN 4**。几何不符合立即中止，
   此步骤前不会有任何 `program`。
5. **备份两次**：`devinfo`/`abl_a`/`abl_b` 各读两次、字节比较一致后落盘；SHA-256 记录到回执。
6. **生成 D1**（§4）：读 `devinfo` 的 `0x10`/`0x18`：
   - `(1,1)` → already-unlocked，**不写 devinfo**；
   - `(0,0)` → 生成 `devinfo-minimal-unlocked.bin`（只改这两个字节，任何其它差异直接报错）；
   - 其它组合 → 报错中止。
7. **空写自检**：先对 `abl_b` program **当前原字节**（1 MiB，来自备份），回读 SHA-256 必须等于
   原备份。这一步证明 program 路径（含数据分批 + ZLP + 回读 raw mode），失败进入回滚/中止，
   此时尚未发生任何真实变更。
8. **写 devinfo**（仅当 D1 生成）：program 4 KiB，回读 SHA-256 必须等于 D1。
9. **写 ABL 槽**：`plan_abl` 只选与候选 ABL 字节不同的槽，按 `abl_a` → `abl_b` 顺序逐个
   program 1 MiB + 回读；相同槽跳过并在结果/回执中记 `slots_unchanged`。
10. **reset**：全部成功后才 `<power value="reset"/>`；reset 失败只记 `reset:false`，
    写入/回读结果仍然成功（`complete:true`）。
11. **回执**：每个阶段都更新 `receipt.json`，成功/失败都落盘。

## 4. D1（minimal-unlock devinfo）规则

与 `foundation/prep/edl.py::_minimal_unlock_devinfo` 完全一致（`MinimalUnlockDevinfo.plan`）：

| 检查 | 规则 | 失败处理 |
|---|---|---|
| 长度 | 必须 4096 字节 | 报错中止，未写任何分区 |
| 魔数 | 前 13 字节 `ANDROID-BOOT!` | 报错中止 |
| flags | `origin[0x10]` + `origin[0x18]` | 读 `flags_before` |
| `(1,1)` | already-unlocked：`generated=false`，不写 devinfo，after=before | 继续 ABL |
| `(0,0)` | 复制 origin，只把 `0x10`/`0x18` 设为 1；校验 changed 恰为 `[0x10,0x18]` | 生成 D1 payload |
| 其它 | 如 `(1,0)`、`(0,1)`、`(2,0)`… | 报错中止，未写任何分区 |

D1 只从**本机备份**生成，不接受外部 devinfo 文件，也不从 HTTP 输入取任何字节。

## 5. 安全门禁（核心）

1. **只读路径永久只读**：CP3 的 `ReadOnlyFirehoseGuard`（仅 `configure/read/power`）仍是
   `FirehoseSession` 的默认 guard；`EdlReadSession` 构造的会话没有任何 `program` 方法，
   `/api/edl/read` 无法 program。`EdlWriteProtocolTest` 用反射断言
   `FirehoseSession` 没有 `program` 方法，并断言只读 guard 仍拒绝 `<program>`。
2. **独立写入 guard**：`FirehoseWriteGuard` 允许 `configure/read/program/power`，显式拒绝
   `erase/patch/write/setbootablestoragedrive/ufs/sparse` 和未知标签；在每次 USB 写入**之前**
   执行。`FirehoseWriteSession` 是唯一能构造 `<program>` 的类，只由显式写入会话创建。
3. **命令由代码常量构造**：`FirehoseWriteXml.buildProgram(lun, startSector, sectors)` 的标签和
   属性名/顺序固定（`SECTOR_SIZE_IN_BYTES`/`num_partition_sectors`/`physical_partition_number`/
   `start_sector`）；坐标只能来自本机 GPT 几何，HTTP 输入不能选择命令、分区或偏移。
4. **写作用域固定**：只允许 `devinfo`(1 扇区)/`abl_a`(256)/`abl_b`(256)，且几何已验证在 LUN 4；
   `FirehoseWriteSession.program` 再次限制 LUN 0–5、单次 ≤ 16 MiB、数据不得超过分区长度。
   没有 userdata、没有 `erase`/`patch`/`write`。
5. **候选 ABL 固定**：大小 + SHA-256 双重校验（§3.1）；build.sh 打包时若候选与已验证值不同会
   告警，运行时仍拒绝写入（`edl_material_missing`）。
6. **HTTP 双重显式确认**：`confirm` 必须精确 `WRITE`（大小写敏感）、`serial` 必须等于 USB 描述符
   里的 8 位 SN、USB 状态必须 `edl-9008` 且已授权；缺一返回 400/409。
7. **单会话互斥**：`/api/edl/read` 与 `/api/edl/write` 共用同一把 EDL 锁；同一时刻只有一个会话能
   占用 USB 管道，另一个返回 `409 operation_busy`。
8. **先自检后真实写入**：空写自检（原字节写回）在 devinfo/ABL 真实写入之前；自检失败不会发生
   任何真实变更。
9. **回滚覆盖所有已尝试槽**：program 尝试在执行命令**之前**登记；任何尝试（含自检）后失败，
   按相反顺序恢复已尝试 ABL 槽，再恢复 devinfo（若尝试过），每次恢复都回读校验。
10. **回滚失败保留 loader**：不发 reset，回执/错误里明确写“回滚失败，已保留 loader 等待恢复”，
    避免用重启掩盖未知状态。

## 6. 失败与回滚语义

```text
失败
 ├─ 尚未发出任何 program（材料/GPT/备份/D1 校验失败）
 │    └─ 不写任何分区；best-effort reset 让相机退出 9008（失败只记录）
 └─ 已发出过 program（含自检）
      ├─ 按相反顺序恢复所有已尝试 ABL 槽的原字节（逐个回读校验）
      ├─ devinfo 若尝试过也恢复原字节（回读校验）
      ├─ 回滚全部成功 → 按 Mac 语义 reset（如果写过东西）→ 错误信息带“已回滚”
      └─ 任一恢复失败 → 不发 reset，保留 loader → 错误信息带“回滚失败，已保留 loader”
```

- 错误消息示例（HTTP `error` 字段）：
  - 回滚成功：`回读校验失败: abl_b（…）；已中止；已回滚所有已尝试分区的原字节`
  - 回滚失败：`…；回滚失败，已保留 loader 等待恢复`
- `receipt.json` 的 `rollback`/`rollback_errors`/`rollback_writes`/`reset_skipped` 记录完整过程，
  失败后可用 `adb pull` 取证。

## 7. 回执（`receipt.json`）

目录：`getExternalFilesDir(null)/edl-writes/edl-write-<UTC yyyyMMdd-HHmmss>/`
真机路径形如
`/storage/emulated/0/Android/data/dev.action5.workbench/files/edl-writes/edl-write-20261202-010203/`。
同秒重名自动追加 `-2`…。

文件：

| 文件 | 说明 |
|---|---|
| `gpt_main0.bin` … `gpt_main5.bin` | 6 个 LUN 主 GPT 原始字节 |
| `devinfo.bin` / `abl_a.bin` / `abl_b.bin` | 两次读取一致后的备份（原始字节） |
| `devinfo-minimal-unlocked.bin` | 仅 `(0,0)` 时生成；写入设备前也落盘留证 |
| `abl_b.self-test.after.bin` | 空写自检后的回读字节 |
| `devinfo.after.bin` / `abl_a.after.bin` / `abl_b.after.bin` | 真实写入后的回读字节 |
| `*_rollback.after.bin` | 失败回滚后的回读字节（如有） |
| `receipt.json` | 每次阶段更新；成功/失败都落盘 |

`receipt.json` 关键字段（schema 2、mode `edl-write`）：

```json
{
  "schema": 2,
  "mode": "edl-write",
  "session": "edl-write-20261202-010203",
  "directory": "…/edl-writes/edl-write-20261202-010203",
  "started_at": "2026-12-02T01:02:03Z",
  "finished_at": "2026-12-02T01:02:31Z",
  "target": {"serial": "0799FF23"},
  "candidate_abl": {"asset": "edl/self-built-abl-2026-11-30.img", "bytes": 1048576,
                    "sha256": "b5c0ce…", "expected_sha256": "b5c0ce…"},
  "sahara": {"serial": "0799FF23", "version": 3},
  "configure": {"MemoryName": "UFS", "MaxPayloadSizeToTargetInBytes": "1048576"},
  "gpt": {"luns": 6, "partitions": {"devinfo": {"lun": 4, "first": 239752, "sectors": 1}, "…": {}}},
  "geometry": {"devinfo": [4, 239752, 1], "abl_a": [4, 66566, 256], "abl_b": [4, 190279, 256]},
  "backup": {"devinfo": {"bytes": 4096, "sha256": "…", "twice": true, "lun": 4, "first": 239752, "sectors": 1}, "…": {}},
  "devinfo": {"before_sha256": "…", "after_sha256": "…",
              "flags_before": {"0x10": 0, "0x18": 0},
              "flags_after": {"0x10": 1, "0x18": 1},
              "generated": true, "status": "generated"},
  "abl": {"candidate_sha256": "b5c0ce…", "slots_written": ["abl_a", "abl_b"], "slots_unchanged": []},
  "self_test": {"abl_b": {"bytes": 1048576, "sha256": "…", "verified": true, "seconds": 1.2}},
  "writes": {"devinfo": {"bytes": 4096, "sha256": "…", "verified": true, "seconds": 0.1}, "abl_a": {}, "abl_b": {}},
  "program_attempts": ["abl_b", "devinfo", "abl_a", "abl_b"],
  "devinfo_program_attempted": true,
  "rollback": null,
  "rollback_errors": null,
  "reset": true,
  "reset_skipped": false,
  "complete": true,
  "ok": true,
  "error": null,
  "stages": [{"stage": "write-start", "at": "0.00", "detail": "…"}]
}
```

## 8. HTTP API `POST /api/edl/write`

路由：`workbench/contract.json` 的 `edlWrite` capability（`mutating:true`）；Android 运行时
`WorkbenchContract.CAPABILITIES` 把 `edlWrite` 置 true（共享文件平台默认仍为 false，由 lead
维护）。请求体：

```json
{"confirm": "WRITE", "serial": "0799FF23"}
```

前置校验（全部通过才会打开 9008）：

| 检查 | 不满足 |
|---|---|
| `x-a5-session`（沿用共享逻辑） | `403 invalid_session` |
| body 是 JSON 对象 | `400 operation_failed` |
| `confirm` 精确等于 `WRITE` | `400 edl_confirm_mismatch` |
| `serial` 是 8 位十六进制，且等于 USB 描述符 `SN:…` | `400 edl_serial_mismatch` |
| USB 状态是 `edl-9008` | `409 edl_not_ready` |
| 9008 已授权 | `409 edl_usb_permission` |
| capability 有实现（runner 存在） | `404 capability_unavailable` |
| 没有其它 EDL 会话在跑 | `409 operation_busy` |

成功响应（前端 `#edl-write` 面板按此渲染）：

```json
{
  "ok": true,
  "session": "edl-write-20261202-010203",
  "directory": "/storage/emulated/0/Android/data/dev.action5.workbench/files/edl-writes/edl-write-20261202-010203",
  "target": {"serial": "0799FF23"},
  "sahara": {"serial": "0799FF23", "version": 3},
  "configure": {"MemoryName": "UFS", "MaxPayloadSizeToTargetInBytes": "1048576"},
  "backup": {
    "devinfo": {"lun": 4, "first": 239752, "sectors": 1, "bytes": 4096, "sha256": "…"},
    "abl_a": {"lun": 4, "first": 66566, "sectors": 256, "bytes": 1048576, "sha256": "…"},
    "abl_b": {"lun": 4, "first": 190279, "sectors": 256, "bytes": 1048576, "sha256": "…"}
  },
  "devinfo": {
    "before_sha256": "…", "after_sha256": "…",
    "flags_before": {"0x10": 0, "0x18": 0},
    "flags_after": {"0x10": 1, "0x18": 1},
    "generated": true, "status": "generated"
  },
  "abl": {"candidate_sha256": "b5c0ce…", "slots_written": ["abl_a", "abl_b"], "slots_unchanged": []},
  "writes": {
    "devinfo": {"bytes": 4096, "sha256": "…", "verified": true},
    "abl_a": {"bytes": 1048576, "sha256": "b5c0ce…", "verified": true},
    "abl_b": {"bytes": 1048576, "sha256": "b5c0ce…", "verified": true}
  },
  "rollback": null,
  "reset": true,
  "complete": true
}
```

失败响应沿用共享合约错误形状（`400`/`409`）：

```json
{"error": "可读错误信息", "code": "edl_write_failed", "contract_version": 1}
```

| HTTP | code | 触发条件 |
|---|---|---|
| 400 | `edl_write_failed` | 会话内协议/回读/回滚失败（error 里注明“已回滚”或“回滚失败，已保留 loader”） |
| 400 | `edl_material_missing` | loader 或候选 ABL 缺失/大小或 SHA-256 与已验证值不一致 |
| 400 | `edl_confirm_mismatch` | `confirm` 不是精确 `WRITE` |
| 400 | `edl_serial_mismatch` | serial 格式无效、USB 描述符无 SN、或与请求 serial 不一致 |
| 400 | `operation_failed` | 请求体不是 JSON 对象 |
| 403 | `invalid_session` | 缺少/过期 `x-a5-session` |
| 404 | `capability_unavailable` | 写入 runner 不存在（防御；Android 已实现） |
| 409 | `edl_not_ready` | 未检测到 9008（或停在 900e/多台） |
| 409 | `edl_usb_permission` | 9008 未授权 |
| 409 | `operation_busy` | 另一个 EDL 读取/写入会话运行中 |

## 9. Capability / 路由表

- `WorkbenchContract.CAPABILITIES`（15 项）：`edlRead=true`、`edlWrite=true`、`edl` 仍 false、
  `flash/adb/package*/nativeExtension` 仍 false。
- `WorkbenchContract.ROUTES`（22 条）：在 `/api/edl/read` 之后新增
  `POST /api/edl/write`，`requires=["edlWrite"]`，与 `workbench/contract.json` 对齐。
- `contract.json` 的 Android 平台默认值：`edlWrite` 仍为 false（该文件由 lead 维护，本工作包
  不改）；Android 只在运行时 Kotlin 表覆盖为 true。`WorkbenchContractTest` 只对
  `edlRead`/`edlWrite` 两项允许“Android 运行时覆盖”，其余 capability 仍严格漂移校验。

## 10. 材料来源、许可与发布风险

| 材料 | 值 | 来源/说明 |
|---|---|---|
| Firehose loader | 1,768,340 B / `b85fb0e651f88f12e3c9b7b56c0f7229449c410f87fc20c6bc35698516383297` | Qualcomm 签名 programmer（RedMagic 8 Gen2/SM8550），CP3 真机已验证可进 Firehose；build.sh 从本地 Images 目录复制到 `assets/edl/RedMagicCommon_8Gen2_devprg` |
| 候选 ABL | 1,048,576 B / `b5c0cebac4b685184f04387e462776d74bdabcc37e5d4793cf1f3ff1f1280734` | 本地自建工程 ABL（2026-11-30），`/Users/raven/Library/Application Support/Action5 Workbench/Images/self-built-abl-2026-11-30.img`；build.sh 优先 `$A5_ABL_CANDIDATE`，否则该路径，复制到 `assets/edl/self-built-abl-2026-11-30.img` |

- **两者都不得随公开发行包分发**：loader 是 Qualcomm/厂商签名的专有 programmer；候选 ABL 是本地
  PoC 实验材料，不是厂商镜像。CP6 必须改为“用户自备/导入”（loader + ABL 都由用户显式提供），
  公开构建不得自动打包。
- 两个 asset 都在 `workbench/android/.gitignore` 忽略（`assets/edl/` 目录 + 显式 ABL 行），不提交
  git。
- 缺失时 build.sh **只告警不失败**：APK 仍可构建；运行时 `/api/edl/write` 返回可读的
  “候选 ABL 缺失 / Firehose loader 缺失”错误（`edl_material_missing`）。
- **APK 内也有材料声明**：build.sh 生成 `assets/edl/NOTICE-cp4.txt`（682 B），随 APK 分发，
  写明这两个文件是本地 PoC 材料、不可再分发，CP6 必须改为用户自备/导入。
- 候选 ABL 在运行时按固定大小 + SHA-256 校验；若用 `A5_ABL_CANDIDATE` 换了不同的 ABL，build.sh
  会告警且运行时拒绝写入（需先离线验证并同步 `EdlWriteMaterial.CANDIDATE_ABL_SHA256` 常量）。

## 11. 构建与测试结果（本回合）

环境与 CP2/CP3 相同（JDK 21 / android-36 / build-tools 35.0.0 / Gradle 8.13 / 离线依赖缓存）。

```bash
cd workbench/android
rm -rf app/build      # 保证 assets 合并从干净状态开始
./build.sh            # 测试 → assembleDebug → 打包/assets 自检
```

执行结果（退出码均为 0）：

| 项 | 值 |
|---|---|
| JVM 测试 | **111 个，0 failures / 0 errors**（CP3 79 + CP4 新增 32） |
| 单测明细 | `EdlProtocolTest` 26、`GptTest` 15、`EdlReadSessionTest` 5、`EdlWriteProtocolTest` 17、`EdlWriteSessionTest` 10、`WorkbenchServerTest` 20、`UsbClassifierTest` 9、`JsonTest` 5、`WorkbenchContractTest` 4 |
| APK | `dist/android/Action5Workbench-2026-12-01-cp4.apk` |
| 大小 | 2,019,033 bytes（1971 KiB） |
| SHA-256 | `0f2a8ae3f14306530d8d34cb8b4073ca4d9f63a2b89aae33eb326464ca6c65d6` |
| 可复现性 | `rm -rf app/build` 后连续两次 clean 构建得到同一 SHA-256 |
| 签名 | Android Debug（非发布签名，与 CP2/CP3 相同） |
| APK 内 loader | 是，1,768,340 B → deflate 816,456 B，SHA-256 `b85fb0e6…`（与源文件一致） |
| APK 内候选 ABL | 是，1,048,576 B → deflate 164,147 B，SHA-256 `b5c0ce…`（与源文件一致） |
| APK 内材料声明 | 是，`assets/edl/NOTICE-cp4.txt`（682 B），写明 loader/候选 ABL 仅限本地 PoC、不可分发 |
| APK 内前端 | `assets/web/{index.html,app.js,style.css,manifest.json}`，`web_dist_sha256=46bd4b07…`；含 `edl/write`/`edl-write`（共享前端由 lead 提供，本工作包未改） |
| dex | `classes3.dex` 含 `AndroidEdlWriteRunner/EdlWriteSession/FirehoseWriteSession/FirehoseWriteGuard/MinimalUnlockDevinfo/AblWritePlan`；无 JUnit/Gson/测试类残留 |
| aapt badging | `package=dev.action5.workbench`、`versionCode=20261201`、`versionName=2026-12-01`、`sdkVersion=26`、`targetSdkVersion=35`、`launchable-activity=.MainActivity` |

新增测试覆盖点：

- **写入 guard**：接受 configure/read/power/program；拒绝 erase/patch/write/
  setbootablestoragedrive/ufs/sparse/未知标签/空命令；只读 guard 仍拒绝 program；
  反射断言 `FirehoseSession` 没有 `program` 方法（写入子类才有）。
- **program 命令**：XML 与代码常量逐字符一致；不足分区长度补 0x00；每批数据后写 ZLP
  （空数组）；>maxPayload 分多批（2 MiB → 2 个 ZLP）；最终 ACK 必需；NAK 上报；超长/非法范围
  在触碰 USB 前拒绝。
- **D1**：`(0,0)`→只改两个字节、`(1,1)`→already-unlocked 不写、混合/魔数/长度错误全部拒绝。
- **ABL plan**：相同跳过、不同写、两槽都不同、材料尺寸异常拒绝。
- **虚拟设备完整写入会话**：备份→D1→空写自检→写 devinfo→写两槽→回读；命令序列
  configure×1 / read×15 / program×3 / power×1（program 顺序 = 自检 abl_b → devinfo → 真实
  abl_b）；落盘文件/回执/hash；设备虚拟镜像最终字节正确、未写槽保持原样。
- **失败路径**：已解锁不写 devinfo；混合 flags 在 program 前中止；回读不一致→回滚并标记回执；
  回滚失败→保留 loader（无 power reset）；自检失败→无真实变更；reset 失败仍 complete；
  几何违规/材料 SHA/尺寸/序列号不匹配在写入前中止。
- **HTTP**：`/api/edl/write` 成功 shape；confirm/serial/USB 状态/权限/材料/失败映射错误码；
  与 `/api/edl/read` 双向互斥（写中读 409、读中写 409）；无 runner 时 capability_unavailable；
  15 capability/22 路由漂移检查。

**本次构建只构建，不执行 `adb install`**；APK 真机安装与写入由 lead 执行。

## 12. 真机验证步骤（交给 lead）

前置条件：Xiaomi 14 已通过无线 ADB 连接（`192.168.31.76:34041`）；相机 `0799FF23` 已在 9008
并通过 USB-C 接到手机；相机保持 9008、不要中途拔线；工作台 App 在前台（本版本无前台服务，写入
期间别锁屏/切走）。**先只读、后写入**：建议先跑一次 `/api/edl/read` 确认 CP3 路径仍正常，再做写入。

```bash
export ANDROID_HOME=/Users/raven/dev/FG2508WB-connect/research/private/tools/runtime/android-sdk
ADB="$ANDROID_HOME/platform-tools/adb"
SERIAL=192.168.31.76:34041

"$ADB" connect "$SERIAL"

# 1. 安装 CP4 APK（调试签名；-r 覆盖，不要清数据）
"$ADB" -s "$SERIAL" install -r --user 0 \
  /Users/raven/dev/action5_enhance/dist/android/Action5Workbench-2026-12-01-cp4.apk

# 2. 启动 App，读取本次 loopback 端口
"$ADB" -s "$SERIAL" shell am start -n dev.action5.workbench/.MainActivity
"$ADB" -s "$SERIAL" logcat -d -s Action5Workbench:I | grep A5_WORKBENCH_URL | tail -1
PORT=<上一条输出中的端口>

# 3. 端口转发 + 读取页面里的 48 位 session token
"$ADB" -s "$SERIAL" forward tcp:"$PORT" tcp:"$PORT"
TOKEN=$(curl -s "http://127.0.0.1:$PORT/" \
  | grep -o 'name="a5-session" content="[0-9a-f]*"' | grep -o '[0-9a-f]\{48\}')

# 4. 先做一次只读回归（可选但推荐）
curl -s -X POST -H "x-a5-session: $TOKEN" -H "content-type: application/json" \
  -d '{}' "http://127.0.0.1:$PORT/api/edl/read" | python3 -m json.tool

# 5. 写入（保持 App 前台、深刷线连接；预计数十秒）
curl -s -X POST -H "x-a5-session: $TOKEN" -H "content-type: application/json" \
  -d '{"confirm":"WRITE","serial":"0799FF23"}' \
  "http://127.0.0.1:$PORT/api/edl/write" | python3 -m json.tool

# 6. 并行看阶段进度（另开终端）
"$ADB" -s "$SERIAL" logcat -s Action5Workbench:I
```

也可以直接在手机页面操作：9008 连接后出现 `#edl-write` 面板 → 点“写入解锁并重启（CP4）”→
两次确认（第二次写明写入期间保持深刷线与前台）→ 等待结果。

期望结果（`0799FF23` 当前为原厂 stock）：

- HTTP 200，`ok:true`、`target.serial=0799FF23`、`sahara.serial=0799FF23`、
  `configure.MemoryName=UFS`；
- `devinfo.flags_before={"0x10":0,"0x18":0}`、`flags_after={"0x10":1,"0x18":1}`、
  `generated:true`、`before_sha256=143869c4…`（CP3 真机 stock devinfo）；
- `backup` 三个分区 hash 与 CP3 真机 stock 一致：
  devinfo `143869c4…`、abl_a/abl_b `c7e1b5c3…`（两槽 stock 相同）；
- 候选 ABL `b5c0ce…` 与两槽 stock 都不同 → `slots_written=["abl_a","abl_b"]`、
  `slots_unchanged=[]`；若现场已写过一次，第二次再跑会显示相应槽 unchanged；
- `writes` 中 devinfo/abl_a/abl_b 均 `verified:true`，sha256 分别为 D1/候选 ABL；
- `rollback:null`、`reset:true`、`complete:true`；
- logcat 依次出现 `sahara-loader-uploaded` → `firehose-configured` → 6 个 `gpt-read-ok` →
  `geometry-validated` → 3 段 `backup-verified` → `devinfo-minimal-validated` →
  `program-self-test-verified` → `devinfo-unlocked` → `abl-written`×2 → `reset-requested`；
- 回执目录内有 `receipt.json`、`gpt_main0..5.bin`、三个备份、D1、回读文件。

reset 后相机退出 9008 并重新启动。**Root 启动验证（由 lead 用 Mac ADB 或 CP5 完成）**：

- 相机正常启动后，cmdline 应含 `mp_state=engineering androidboot.secure_debug=1`；
- `adb shell id` 应为 `uid=0(root)`；系统自带 `adbd.service` 自启；
- 本轮 CP4 **只负责写入**，不验证也不声称 Root 已通过。

失败处理：

| 现象 | 处理 |
|---|---|
| `400 edl_material_missing` | APK 内没有 loader/候选 ABL，或候选 SHA 与已验证值不一致；不要在真机上绕过，先核对构建 |
| `400 edl_confirm_mismatch` / `edl_serial_mismatch` | 请求体不符；确认 serial 与 USB 描述符 SN 一致 |
| `409 edl_not_ready` / `edl_usb_permission` | 相机不在 9008 / 未授权；按 CP3 提示重新进入 9008、允许 USB 弹窗 |
| `409 operation_busy` | 另一个 EDL 读取/写入未结束；等待或重启 App |
| `400 edl_write_failed` + error 含“已回滚” | 写入失败但已恢复原字节；相机按 reset 行为重启，可直接再试一次 |
| `400 edl_write_failed` + error 含“回滚失败” | 相机可能停在 loader、状态未知；**不要重复写**，保留现场，先 pull `receipt.json`，用 macOS 工作台/既有 `foundation/prep` 恢复路线处理 |
| 写入期间 App 被系统回收/拔线 | 会话中断；相机可能停在 9008 loader；重新插拔/重新进入 9008 后先只读确认，再决定是否重试 |

取证：`adb pull /storage/emulated/0/Android/data/dev.action5.workbench/files/edl-writes/`，并用
`sha256sum` 独立复核回执里的 hash。

**回退到原厂（本工作包不提供 App 内按钮）**：本次写入前的 `devinfo.bin`/`abl_a.bin`/`abl_b.bin`
都在回执目录；原厂恢复继续走 macOS 工作台/`foundation/prep` 已验收路线。CP4 不新增恢复路由，
避免在 Android 侧出现第二条未经真机验证的写入路径。

## 13. 未验证项与已知风险

需真机验证（本回合全部未测）：

- **Android USB Host 的零长度 `bulkTransfer` 是否等价于 ZLP**：program 的每批数据后需要发空包；
  Android 侧用 `bulkTransfer(endpoint, ByteArray(0), 0, timeout)`，桌面 pyusb 的
  `EP_OUT.write(b'')` 已验证，但 Android USB Host 未验证。若 loader 不接受，会卡在 program
  完成 ACK → 会话在**空写自检**阶段失败，按回滚/中止处理，不会发生真实变更。
- program 后 raw mode 回读是否立即可用（loader 状态机）；失败同样在自检/回读阶段暴露。
- 1 MiB ABL 写入/回读在手机 USB Host 上的耗时与稳定性（USBFS 16 KiB 分块、ZLP 次数）。
- loader 上传后的重连/二次授权（CP3 真机已验证读取路径；写入路径复用同一实现）。
- `reset` 后相机是否完整重启并退出 9008（ACK≠重启完成，需现场观察）。
- 真机写入后 Root/cmdline/服务验收（lead 执行）。

已知风险：

- **候选 ABL 许可/来源**：本地自建 PoC 材料，绝不可随公开包分发；运行时固定 SHA 校验只保证
  “写的是这次验证的那份”，不等于该 ABL 在所有固件版本上都安全。
- **无前台服务**：写入会话运行在 HTTP 线程；App 退后台可能被系统回收。写入期间保持前台，
  CP5 前应补最小前台服务（通知 + `startForeground`）。
- **失败可能停在 loader**：回滚失败时刻意不 reset，需要人工恢复；不会留下“已写一半却假装成功”
  的回执。
- **只读保证仍是工程约束而非形式化证明**：读路径没有 program API + 默认只读 guard + 反射/白名单
  测试；写入路径独立 guard + 固定命令常量 + 单测。若未来有人把写入会话接进读路由，需要重新评审。
- **contract.json 漂移**：Android 运行时 `edlWrite=true`，共享 contract.json 平台默认仍 false；
  何时把该平台值写入共享合约由 lead 决定。
- **APK 体积**：loader+候选 ABL 使 APK 约 2.0 MB（deflate 后约 0.98 MB）；公开构建必须移除/
  改为用户导入。

## 14. 文件清单

| 路径 | 说明 |
|---|---|
| `workbench/android/app/src/main/java/dev/action5/workbench/EdlProtocol.kt` | 修改：`FirehoseCommandGuard` 注入、`FirehoseSession` open + protected 原语；只读默认不变 |
| `workbench/android/app/src/main/java/dev/action5/workbench/EdlWriteProtocol.kt` | 新增：`FirehoseWriteGuard`、`FirehoseWriteXml.buildProgram`、`FirehoseWriteSession.program`（数据分批+ZLP+ACK） |
| `workbench/android/app/src/main/java/dev/action5/workbench/EdlWriteSession.kt` | 新增：写入编排、D1、ABL plan、回读校验、回滚、回执、结果模型、`EdlWriteRunner` 接口 |
| `workbench/android/app/src/main/java/dev/action5/workbench/AndroidEdlWriteRunner.kt` | 新增：Android USB Host 写入 runner（SN 校验、权限、asset、重连、错误映射） |
| `workbench/android/app/src/main/java/dev/action5/workbench/WorkbenchServer.kt` | 修改：`POST /api/edl/write` 校验/响应、共享 EDL 锁 |
| `workbench/android/app/src/main/java/dev/action5/workbench/WorkbenchContract.kt` | 修改：`edlWrite=true` + 路由（15/22） |
| `workbench/android/app/src/main/java/dev/action5/workbench/MainActivity.kt` | 修改：候选 ABL asset + 写入 runner 接线 |
| `workbench/android/app/src/main/java/dev/action5/workbench/UsbClassifier.kt` | 修改：9008 状态提示 |
| `workbench/android/app/src/test/java/dev/action5/workbench/TestFixtures.kt` | 修改：虚拟 Firehose 的 program/数据/ZLP/故障注入 |
| `workbench/android/app/src/test/java/dev/action5/workbench/EdlWriteProtocolTest.kt` | 新增：17 项写入协议/D1/plan 测试 |
| `workbench/android/app/src/test/java/dev/action5/workbench/EdlWriteSessionTest.kt` | 新增：10 项虚拟设备写入/回滚测试 |
| `workbench/android/app/src/test/java/dev/action5/workbench/WorkbenchServerTest.kt` | 修改：+5 项 `/api/edl/write` 测试 |
| `workbench/android/app/src/test/java/dev/action5/workbench/WorkbenchContractTest.kt` | 修改：edlWrite 运行时覆盖 |
| `workbench/android/build.sh` | 修改：候选 ABL 复制/告警、cp4 APK、loader+ABL 资产自检 |
| `workbench/android/.gitignore` | 修改：显式忽略候选 ABL |
| `dist/android/Action5Workbench-2026-12-01-cp4.apk` | 本地构建产物（gitignored） |
| `release/WORKBENCH_ANDROID_CP4_2026-12-01.md` | 本文件 |

## 15. 与 CP3 的关系

- CP3 的只读 EDL（Sahara/Firehose、GPT、备份、reset）代码路径**未改变语义**：`EdlReadSession`
  仍用 `FirehoseSession` + `ReadOnlyFirehoseGuard`，`/api/edl/read` 永久只读；CP3 的 79 项测试
  全部保留并通过。
- CP4 在同一 Sahara/Firehose 基础上新增独立写入会话与独立 guard；读/写共用同一把 EDL 锁和同一
  USB 重连逻辑（写入 runner 与 CP3 runner 的 USB 层保持同构，便于现场对照）。
- CP3 真机已验证的 stock hash（devinfo `143869c4…`、abl_a/abl_b `c7e1b5c3…`）是 CP4 写入前
  备份校验的现场期望值；若现场读出的 hash 不同，先停下核对，不要写入。

## 16. 2026-12-02 01:54 真机写入与二次 Root 验收通过

相机 `0799FF23` 在 9008（`QUSB_BULK_CID:0437_SN:0799FF23`）接到 Xiaomi 14，无线 ADB 下 `POST /api/edl/write`：

- HTTP **200**，耗时 **约 3.48 秒**；
- 写入前只读预检（同一 APK 的 `/api/edl/read`）确认原厂 hash：devinfo `143869c4…`、abl_a/abl_b `c7e1b5c3…`；
- 空写自检：把 abl_b 当前原字节 program 后回读，sha256 仍为 `c7e1b5c3…`，证明 program/ZLP/回读路径；
- D1 devinfo：`143869c4…` → `68a2e0f4a665a739e38418b5384c1b8f8c942c067d64fb150854d489ed15862d`，flags `0x10=0,0x18=0` → `1,1`；回读一致；
- 候选 ABL `b5c0cebac4b685184f04387e462776d74bdabcc37e5d4793cf1f3ff1f1280734` 写入 abl_a 与 abl_b 两槽；两槽回读一致；
- `rollback=null`、`reset=true`、`complete=true`；回执已拉回本机：
  `dist/android/cp4-edl-write-20261201-175409/receipt.json`（SHA-256 `e33d5070…`）。

### 独立 Root 验收（Mac ADB）

相机 reset 后改接 Mac，ADB 设备 `123456789ABCDEF`（`product:qcs8550_ac204`）：

```text
uid=0(root) gid=0(root) groups=0(root),1004,1007,1011,1015(sdcard),1028,3001,3002,3003(inet),3006
mp_state=engineering
androidboot.secure_debug=1
androidboot.access_control=1
boot_id=399fe467-3950-41a9-ae41-f7f9638b0154
dji_system=active  dji_camera3=active  adbd=active
```

用 root shell 直接读分区做独立复核：

```text
devinfo  68a2e0f4…5862d  (与 D1 回执一致)
abl_a    b5c0ce…80734   (候选工程 ABL)
abl_b    b5c0ce…80734
```

结论：Android CP4 的写入、空写自检、回读校验、reset 与二次 Root 启动全部真机通过；userdata 未写。

### 产物

- APK：`dist/android/Action5Workbench-2026-12-01-cp4.apk`，2,019,033 bytes，SHA-256 `0f2a8ae3f14306530d8d34cb8b4073ca4d9f63a2b89aae33eb326464ca6c65d6`（已安装到手机）。
- 共享 web-dist：`46bd4b07…`。
- 代码：CP4 工作树提交见后续 `feat(workbench): CP4...`。

### 后续

- Root 验收目前由 Mac ADB 完成；Android App 自身应具备同一能力 → CP5A 正在实现（USB Host ADB client + `/api/adb/verify` + `adb=true`）。
- CP5B（包导入/安装/卸载/回退）仍需实现；用户明确要求 Android App 最终与 Mac 功能对齐。
- 实验机现已 Root；要回到 stock 可用 Workbench/Mac 或后续 CP5B 的回滚路径；日用机未动。
