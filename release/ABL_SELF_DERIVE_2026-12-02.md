# Action 5 工作台 Android ABL 自取改造（CP4-after-self-derivation，2026-12-02）

日期：2026-12-02  
分支/基线：`main` 工作树（基线 `b617ea0`，任务书写明的 `e094bcc` 之后一个文档提交）  
任务：共享任务 `task-12`（ABL 自取改造 1/2，Android 端）  
写作用域：`workbench/android/**`、本文件；另按构建要求产出 `dist/android/Action5Workbench-2026-12-01-ablderive.apk`  
关联：CP4 写入流程见 [WORKBENCH_ANDROID_CP4_2026-12-01.md](WORKBENCH_ANDROID_CP4_2026-12-01.md)；CP5B 见
[WORKBENCH_ANDROID_CP5B_2026-12-01.md](WORKBENCH_ANDROID_CP5B_2026-12-01.md)

**本回合结论：离线实现、APK 构建与 224 项 JVM 测试全部通过（0 failures / 0 errors / 0 skipped）。
本回合没有安装 APK、没有连接设备、没有执行任何 adb/EDL 命令、没有写任何分区、没有操作相机。
真机 9008 写入由 lead 验证，本文不声称真机已通过。** 本文中的“派生 ABL SHA-256”是本机
XZ-for-Java 编码器的确定性输出，不是 Python/liblzma 参考候选的字节复刻。

## 1. 改动目标与边界

CP4 原来把“本机自建工程 ABL（`self-built-abl-2026-11-30.img`，SHA-256 `b5c0ce…`）”作为
APK asset 打包，写入时仅做大小 + SHA-256 校验。本次改为：

1. **APK 不再包含任何候选 ABL**；
2. 写入会话在备份完 `devinfo`/`abl_a`/`abl_b` 后，用本机 **stock ABL**（优先 `abl_a`，其次
   `abl_b`）**现场派生**候选 ABL（解析 ELF/FV/FFS/LZMA、解压 PE、打两条指令补丁、重新 LZMA
   压缩、重建 FV/FFS 校验和与 PH2 SHA-384、pad 1 MiB）；
3. 派生结果在写入两槽前做完整结构自检；本机 ABL 不是已知 stock 基线时 **fail-closed**
   （`abl_stock_mismatch`），不写任何分区；
4. loader（`RedMagicCommon_8Gen2_devprg`）仍保留在 APK：用户已明确同意 loader 本地打包，
   但再分发许可风险由发布方承担（用户已明确同意本地打包）。

边界（本回合未改）：

- 不改 `workbench/web`、`workbench/contract.json`、`workbench/local-server.mjs`、macOS
  `foundation/**`、根 `tests/**`、`dist/web-dist`；
- 不改共享 API 合约与前端；`/api/edl/write` 成功回执只**新增**字段，前端会忽略；
- 不写 userdata，不引入 `erase`/`patch`/`write` 等命令；
- 不回退 CP4 的“先自检空写、后真实写入、失败回滚、回滚失败保留 loader”逻辑。

## 2. 数据流（写入会话中的位置）

```text
POST /api/edl/write（HTTP 双重确认）
  └─ AndroidEdlWriteRunner：枚举 9008 / USB 授权 / SN 校验 / 读取 loader asset
      └─ EdlWriteSession.execute()
          1. Sahara loader 上传 + Firehose configure
          2. 读 6 个 LUN 主 GPT，校验 boot_geometry（devinfo/abl_a/abl_b 在 LUN 4）
          3. 每个 boot 分区读两次、比较一致后落盘备份
          4. ★ AblPatcher：从本机 stock 槽派生 1 MiB 候选 ABL（本文件重点）
              - abl_a 是 stock → 用 abl_a；否则 abl_b 是 stock → 用 abl_b
              - 都不是 → abl_stock_mismatch，中止（已备份，尚未 program）
              - 派生结果写 abl-derived.bin 留证，并做结构自检
          5. D1 devinfo 计划（(1,1) 已解锁不写；(0,0) 只改 0x10/0x18；其余中止）
          6. 空写自检（program abl_b 原字节 + 回读）
          7. 写 devinfo（若生成）
          8. 写与派生 ABL 不同的 ABL 槽（相同槽跳过）
          9. 成功 → reset；失败 → 按相反顺序回滚已 program 的槽
```

与 CP4 的差异只有第 4 步：候选 ABL 的来源从“APK asset”变成“本机 stock 备份 + 现场派生”。
`program`/回读/回滚/`reset` 的代码路径完全复用，guard 与 receipt 语义不变。

## 3. Stock 基线（唯一允许的输入）

| 项 | 值 |
|---|---|
| 输入 | 本机 `abl_a`/`abl_b` 分区读回（1 MiB） |
| 大小 | 1,048,576 bytes（256 × 4096） |
| SHA-256 | `c7e1b5c33a4ef860e5f8085cba5340694c93f1a56b79b25a667a5a1a296cb469` |
| stock ELF 逻辑长度 | 212,792 bytes（`0x33F38`），其后到 1 MiB 为 `0x00` padding |
| 来源（本机验证 fixture） | `dist/android/cp3-edl-read-20261201-172430/abl_a.bin`（CP3 真机只读读回） |
| 固件版本 | `10.00.16.13`（与 `action5/image/10.00.16.13_20260107/firmware-update/abl.elf` 同源） |

**跨固件边界（重要）**：本实现只接受上述**完整分区 SHA-256**。不同固件版本、不同构建、
被前一次 CP4 写入过的槽（例如当前两槽仍是 `b5c0ce…`）、截断读回、全 0/全 FF 镜像，都会返回
`abl_stock_mismatch`；不存在“尽量找相近 offset”的猜测逻辑。原因：两条补丁的 PE RVA、
FV/FFS/LZMA 布局、PH2 hash 条目位置都与这一构建绑定，跨固件打补丁是静默变砖风险。
若 lead 以后要在别的固件上使用，需要先离线重新验证布局常量与补丁（属于新的基线工作）。

> **2026-12-07 现场反馈补充**：测试群粉丝在 **01.05.03.20** 上触发 `abl_stock_mismatch`（`abl_a=0529…`、`abl_b=91a3…`）。已核实 `0529…` 就是 01.05.03.20 的 stock ABL（ELF 编译日期 Jul 30 2025，与本机实验机原厂槽 a 备份一致），两条补丁位与周边函数同 c7e1 逐字节一致，离线派生可成功（patched payload `747ecaaa…`），但**未上机**且扩展链只在 01.06.01.04 验收。处置：先升级固件到 01.06.01.04。详见 [SUPPORT_ABL_BASELINE_2026-12-07.md](SUPPORT_ABL_BASELINE_2026-12-07.md)。

## 4. 结构解析（严格校验式）

`AblPatcher` 不使用“硬编码 offset 直接 slice”的裸实现：每个字段都从字节里解析出来，再与已验证
的 stock 常量交叉校验；任何不一致都 fail-closed。解析出的关键布局：

```text
1 MiB 分区镜像
  [0x00000 .. 0x33F38)  ELF32 LE（EM_ARM，ET_EXEC），3 个 program header
  [0x33F38 .. 0x100000) 0x00 padding（835,784 B）

ELF（文件逻辑长度 212,792 B）
  [0x00000 .. 0x00094)  PH0：ELF header + phdrs（148 B，被 PH2 的 SHA-384 覆盖）
  [0x01000 .. 0x33000)  PH1：UEFI firmware volume（FV，204,800 B，p_vaddr 0x9FA00000）
  [0x33000 .. 0x33F38)  PH2：Qualcomm hash/signature 段（3,896 B）

FV（204,800 B）
  [0x000 .. 0x048)  FV header：`_FVH` @0x28、FV 长度 @0x20=204800、
                    HeaderLength @0x30=72、checksum @0x32、ext header @0x34=0、
                    revision @0x37=2、block map 400×512
  [0x048 .. 0x26740) 1 个 FFS 文件（type 0x0B=FV_IMAGE，state 0xF8，file checksum 0xAA）
  [0x26740 .. 0x32000) 0xFF 擦除空闲区

FFS 文件（24 B header + 1 个 GUIDed section）
  data = section：3 B size + type 0x02 + GUID ee4e5898-3914-4259-9d6e-dc7bd79403cf
         + dataoffset 0x18 + attributes 1
  payload = raw LZMA1 `.lzma`：props 0x5D、dict 16 MiB、usize 528,584
  stock 位置：FFS @FV+0x48、GUID section @FV+0x60、LZMA 流绝对 0x1078 = 4216、157,378 B

解压后的 UEFI payload（528,584 B）
  [0x000 .. 0x008)  opaque 8 B prefix（04 00 00 19 c4 10 08 17）
  [0x008 .. 0x810C8) inner FV（528,576 B）：PAD @0x48、APP @0x78、
                     USER_INTERFACE section @0x90（"LinuxLoader"）、PE32 section @0xAC
  payload 0xB8 起 ARM64 PE32+（0x81000 B，SHA-256 05e84783…）
  区段：.text VA/raw 0x1000+0x61000、.data 0x62000、.reloc 0x80000

PH2（3,896 B，stock SHA-256 6b64d407…）
  [0x000 .. 0x1B0) hash 表：PH0 SHA-384 @0x120、PH1 SHA-384 @0x150（=336）、
                    0x180 起 48 B 全 0
  [0x1B0 .. 0x217) ECDSA P-384 DER 签名（覆盖 PH2[0, 0x1B0)）
  [0x218 .. 0xA71) X.509 证书链；其余 0xFF padding
```

解析器逐项校验（任一失败 → `abl_stock_mismatch`）：ELF magic/class/endian/type/machine/
版本/`e_phoff`/`e_phentsize`/`e_phnum`、三个 phdr 的全部字段、PH1/PH2 offset+size；FV
signature/长度/HeaderLength/checksum/ext-header/revision/fs-GUID/block map；FFS type/state/
file-checksum/header-checksum/size；GUID section size/type/GUID/dataoffset/attributes；LZMA
props/lc/lp/pb/dict/usize；FFS 后空闲区必须全 0xFF；inner FV 的 checksum/长度/FFS/PE32
section；PE machine/magic/ImageBase/alignment/SizeOfImage/EntryPoint/section 表（3 节）与
PE SHA-256；PH2 中 SHA-384(PH1) 条目必须恰好位于 0x150；ELF 逻辑尾后必须全 0x00。

## 5. 两条指令补丁

在**解压后的 payload** 上按 PE 区段表把 RVA 映射到文件 offset，先校验原字节，再替换：

| # | PE RVA | payload offset | 原字节 | 新字节 | 语义 |
|---|---|---|---|---|---|
| 0 | `0x4a5e4` | `0x4A69C` (304,796) | `36 01 08 2a` | `36 00 80 52` | `orr w22, w9, w8` → `mov w22, #1`：强制 w22=1，复现 author/factory ABL 的运行时状态 |
| 1 | `0x4a5f4` | `0x4A6AC` (304,812) | `a8 01 00 34` | `1f 20 03 d5` | `cbz w8, #0x4a628` → `NOP`：无条件走 engineering 分支，不再依赖 `[x19+0x438]` |

依据：`action5/work/2026-11-30_abl_reverse/tools/specs/cand_c_w22_minimal.json`（候选 C，
minimal patch，已真机 root 验证的候选方案）。打完补丁的 payload SHA-256 必须等于
`70d1263682c7c2c3bc0792132b1375c0e4c609fb058e4e867d3544044cb940ec`（来自 reference
`cand_c_w22_minimal.meta.json`），否则中止。

## 6. LZMA 重新压缩

| 参数 | 值 |
|---|---|
| 库 | XZ for Java 1.10（`org.tukaani:xz:1.10`，public domain，本地 jar） |
| jar | `workbench/android/app/libs/xz-1.10.jar`，168,569 B |
| jar SHA-256 | `95c63c1a55b22dd6453890a419cc1a640f790bbf7d8ae82db1e30aefefb08888` |
| 格式 | `.lzma`（LZMA_Alone）：13 B header（props 0x5D + u32 dict + u64 usize）+ raw LZMA1 |
| 参数 | dict 16 MiB、lc=3、lp=0、pb=2、MODE_NORMAL、nice_len=32、MF_BT4、depth=0 |
| 编码内存 | `getEncoderMemoryUsage() = 189,370 KiB`（≈185 MiB） |
| 自检 | 压缩后立即用同一库解压，必须与 patched payload 逐字节一致；header props/dict/usize 必须正确 |
| 输出大小 | 本机确定性结果 157,474 B（vendored 原始流 157,378 B；Python/liblzma 参考 157,399 B） |

XZ for Java 是独立实现，**不追求与 liblzma 字节相同**；本机重复构建/测试已验证同一 jar + 同一
参数下输出完全确定。`LZMAOutputStream` 使用“已知输入长度、无 end marker”的 `.lzma` 形式，
与本项目参考工具使用 `lzma.FORMAT_ALONE` 的流语义一致（Python 可正常解压 Java 流，测试中已
交叉验证）。

内存注意：编码器约 185 MiB。APK 的 `<application>` 增加了 `android:largeHeap="true"`（本应用
是本地侧载研究工具，非商店应用），并在 `AblPatcher.compressPayload` 里做软检查：若所需内存超过
当前堆上限的 3/4，直接以可读错误中止，不会触发 OOM 崩溃。

## 7. 重建（FV/FFS/PH2 与 1 MiB padding）

在解压出的 payload 打补丁、重新压缩后，`AblPatcher.rebuild` 做如下重建（与 Python 参考
`abl_common.rebuild_image` 语义一致）：

1. **GUID section**：`size = 24 + lzma_stream.length`（3 B LE）；type `0x02`；GUID 原样；
   dataoffset `0x18`；attributes `1`；payload 写新 LZMA 流；
2. **FFS header（24 B）**：复制 stock header，清 `0x10/0x11`（checksum）与 `0x11`（file
   checksum），写 3 B `size = 24 + section_size`；`header checksum = (0x100 - sum(bytes[0:23],
   checksum=0)) & 0xFF`；file checksum 写 `0xAA`；state 保留 `0xF8`；type 保留 `0x0B`；
3. **FV**：新缓冲 204,800 B 全 0xFF；复制 stock FV header（72 B）；在 `0x48` 放新 FFS
   header + section；重算 16-bit FV header checksum（`(0x10000 - sum16(header, checksum=0))
   & 0xFFFF`）写回 `0x32`；空闲区保持 0xFF；
4. **ELF**：`image[0..0x1000)` + 新 FV + `image[0x33000..1MiB)`（PH2 + padding）；
5. **PH2**：复制 stock PH2；用 `SHA-384(old PH1)` 找到 48 B 哈希条目（stock 恰为 offset
   `0x150=336`），替换为 `SHA-384(new PH1)`；**PH2 其余字节（签名、证书、padding）逐字节
   不变**；测试显式断言“派生 PH2 与 stock PH2 只在 336..384 不同”；
6. **padding**：输出必须正好 1,048,576 B；`0x33F38` 之后必须全 0x00。

重建完成后立即用同一解析器重新解析派生镜像并校验：
FV/FFS checksum 有效；LZMA header 正确；payload 解压回 patched payload（`70d126…`）；两条补丁
字节存在；PH2 hash 条目唯一且等于 `SHA-384(new PH1)`；PH2 其余字节与 stock 一致；尾部 0 padding；
输出 1 MiB。任何一项失败返回 `edl_write_failed`（内部自检失败），不写入。

### 结果与参考候选的关系

| 项 | 本机 Android 派生（XZ for Java） | Python 参考候选（liblzma） |
|---|---|---|
| 输出大小 | 1,048,576 B | 1,048,576 B |
| payload SHA-256 | `70d1263682c7c2c3bc0792132b1375c0e4c609fb058e4e867d3544044cb940ec` | 同左 |
| LZMA 流大小 | 157,474 B | 157,399 B |
| FV header checksum | 54,077（`0xD33D`，header 未变） | 54,077 |
| FFS header checksum | `0x07` | `0x52` |
| SHA-384(新 PH1) | `6ec4bd3a4db47f59d89b553fea61bccd2579f217c9852bc04595278d40cac3637f1de01a82742e03cce8cc4b215337fe` | `23ef3ddf7d92c8df093e1d8ddbb3760614a09eb31a7e6f41d4210ecce520ef29401939050cf993595ae9edf3b67522d0` |
| 派生镜像 SHA-256 | `0c1f0f68d49755fc75315bf319af424dfa1875c7de4cd1a367e43d3154b11125` | `b5c0cebac4b685184f04387e462776d74bdabcc37e5d4793cf1f3ff1f1280734` |
| PH2 ECDSA 签名 | 未重签（无私钥），与 stock 相同 → 对改动后的 hash 表无效 | 同 |

“派生镜像 SHA-256 不同”是预期的（编码器不同），结构语义（payload、PE、FV/FFS 布局、PH2
条目位置、1 MiB padding）一致；`AblPatcherTest` 在参考候选文件存在时做交叉校验并断言这一点。
**因此不能把 `0c1f0f68…` 当成“已真机验证的候选”**；真机是否接受由 lead 的 9008 写入 + 启动
验证决定。

## 8. 失败语义

| 条件 | 错误码 | 发生时机 | 设备状态 |
|---|---|---|---|
| 输入不是 1 MiB | `abl_stock_mismatch` | 尚未打开设备（Android runner 在备份前不派生；实际在备份后、任何 program 前） | 只读备份已落盘；best-effort reset |
| 输入大小对但 SHA-256 ≠ stock | `abl_stock_mismatch` | 同上 | 同上 |
| `abl_a`/`abl_b` 都不是 stock | `abl_stock_mismatch`（消息列出两槽实际 SHA-256） | 备份后、D1/自检/写入前 | 无 program；best-effort reset；回执记录 failed |
| stock 结构自检失败（理论上被 SHA 排除） | `abl_stock_mismatch` | 同上 | 同上 |
| 派生/重建/自检失败（含内存不足、LZMA 异常） | `edl_write_failed` | 同上 | 同上 |
| loader 缺失 | `edl_material_missing` | 打开设备前 | 不接触设备 |
| 已有 program 后失败 | `edl_write_failed` | 写入阶段 | 复用 CP4 回滚；回滚失败保留 loader |

错误消息示例：

```text
本机 ABL 不是已知 stock 基线（abl_a 1048576B sha256=…；abl_b 1048576B sha256=…；
预期 c7e1b5c3…）。为避免跨固件/跨版本猜测，拒绝派生候选 ABL；已中止，未写任何分区。
```

`EdlWriteSession` 的失败收尾会保留 `abl_stock_mismatch` / `edl_material_missing` 错误码
（其余失败统一 `edl_write_failed`），HTTP 映射均为 400（USB 状态类仍为 409）。

## 9. 集成改动（文件清单）

`workbench/android/**`：

```text
app/src/main/java/dev/action5/workbench/
  AblPatcher.kt           # 新增：stock 解析/补丁/LZMA/FV-FFS-PH2 重建/自检（纯 Kotlin+JVM）
  EdlWriteSession.kt      # 修改：材料只剩 loader；备份后派生候选；回执/结果新增派生字段
  AndroidEdlWriteRunner.kt# 修改：移除候选 ABL asset 读取与 provider
  MainActivity.kt         # 修改：移除候选 ABL asset provider 接线
  WorkbenchServer.kt      # 修改：/api/edl/write 成功回执 abl 增加派生字段
  EdlProtocol.kt          # 修改：新增错误码 abl_stock_mismatch
  AndroidManifest.xml     # 修改：android:largeHeap="true"（LZMA 编码内存）
app/src/test/java/dev/action5/workbench/
  AblPatcherTest.kt       # 新增：11 项 fixture/结构/补丁/LZMA/PH2/失败/参考交叉测试
  EdlWriteSessionTest.kt  # 修改：注入 AblDeriver；新增非 stock fail-closed 测试
  WorkbenchServerTest.kt  # 修改：写入回执 fake/断言加入派生字段
app/libs/
  xz-1.10.jar             # 新增（public domain）
  NOTICE-xz-1.10.txt      # 新增：来源/SHA/许可证/用途
app/build.gradle.kts      # 修改：implementation(files("libs/xz-1.10.jar"))；单测 maxHeapSize=1g
.gitignore                # 修改：注释更新（候选 ABL 不再打包）
build.sh                  # 修改：不再复制/检查候选 ABL；复制 stock fixture；xz jar 校验；
                          #       APK 名 ablderive；loader 正检查 + 候选 ABL 负检查 + dex 检查
```

共享接口/前端未改：`workbench/contract.json`、`workbench/web/**`、`local-server.mjs`、
`foundation/**`、根 `tests/**`、`dist/web-dist/**` 均无本任务 diff。

### `/api/edl/write` 成功回执新增字段（旧字段保留）

```json
"abl": {
  "derived": true,
  "source_slot": "abl_a",
  "source_sha256": "c7e1b5c3…",
  "payload_sha256": "70d12636…",
  "derived_sha256": "0c1f0f68…",
  "candidate_sha256": "0c1f0f68…",
  "slots_written": ["abl_a", "abl_b"],
  "slots_unchanged": []
}
```

`candidate_sha256` 保留为 `derived_sha256` 的别名（避免前端/旧测试断链）；`abl.derived=true`
表示本次写入的 ABL 是设备现场派生而非 APK 预置。前端无需改动。

### `receipt.json` 变化

- `candidate_abl`：不再是 `{asset, bytes, sha256, expected_sha256}`，改为派生记录：
  `derived/source_slot/source_sha256/payload_sha256/derived_sha256/sha256/bytes/
  lzma_stream_size/fv_checksum/ffs_header_checksum/sha384_ph1/ph2_hash_entry_offsets/
  reference_image_sha256/matches_reference_image/elapsed_ms`；
- `abl`：新增 `derived/source_slot/source_sha256/payload_sha256/derived_sha256`；
- 会话目录新增证据文件 `abl-derived.bin`（派生出的 1 MiB 镜像，写入前落盘）。

## 10. APK/资产变化

| 项 | CP4 旧 APK（`-cp4` / `-cp5b`） | 本次 APK（`-ablderive`） |
|---|---|---|
| 候选 ABL asset | 有（`assets/edl/self-built-abl-2026-11-30.img`） | **无**（构建时负检查：出现即失败） |
| Firehose loader asset | 有（本地 PoC） | **保留并随公开 APK 打包**（用户明确同意；Qualcomm 签名材料，再分发许可风险由发布方承担） |
| `assets/edl/NOTICE-cp4.txt` | 两个文件均声明 | 更新：候选 ABL 不再打包；loader 本地授权并随 APK；派生结果不落发行物 |
| XZ for Java | 无 | `app/libs/xz-1.10.jar`（public domain，SHA-256 固定） |
| dex | 无 ABL 派生类 | 含 `AblPatcher` + `org.tukaani.xz.LZMA(Input|Output)Stream` |
| Java heap | 默认 | `largeHeap=true` |

`build.sh` 的自检（失败即退出非 0）：

1. xz jar 存在且 SHA-256 = `95c63c1a…`；
2. stock fixture（若提供）SHA-256 = `c7e1b5c3…`（不匹配直接失败，避免用错 fixture 测）；
3. loader 在 APK 内且 SHA-256 = `b85fb0e6…`；
4. APK 内**没有** `assets/edl/*.img` / `self-built-abl`；
5. APK 内 `NOTICE-cp4.txt` 内容含不可分发声明；
6. dex 含 `AblPatcher` 与 XZ LZMA 类；
7. 共享前端 / CP5B 支持资产 / 能力包清单检查保持原样通过。

## 11. 测试

本回合 JVM 测试：**224 项，0 failures / 0 errors / 0 skipped**（`./build.sh` 实测，见 §12）。
相对改造前的 212 项：新增 12 项（`AblPatcherTest` 11 项 + `EdlWriteSessionTest` 由 10 → 11）。

`AblPatcherTest`（11 项，需要 stock fixture；缺失时 11 项全部 `Assume` skip，构建仍成功）：

1. `stock fixture is the pinned baseline`：fixture 大小 + SHA-256 + `isStockAbl`；
2. `stock LZMA stream decompresses and recompresses in memory`：header props/dict/usize、
   解压 payload（19e7e3c2…）、重压缩 header/roundtrip；
3. `two instruction patches produce the pinned payload digest`：patched SHA 70d126…、恰好 7 个
   变化字节、两处新指令；
4. `derive produces the verified one megabyte engineering image`：1 MiB、source slot/sha、
   payload sha、派生 SHA 固定值 `0c1f0f68…`、LZMA 157,474、FV/FFS checksum、PH2 条目、
   与参考 SHA 不同；
5. `PH2 hash equals SHA-384 of the rebuilt PH1 and other PH2 bytes are preserved`：
   独立计算 SHA-384(new PH1)、PH2 只在 336..384 变化、签名/证书不变；
6. `derived image keeps the ELF extent, free space and zero tail`：ELF header 不变、
   0x33F38 后全 0、FV 空闲区 0xFF；
7. `derived image re-parses with valid FV and FFS checksums and payload roundtrip`：
   `verifyDerived` 全字段通过 + 重新解压得到 patched payload；
8. `derivation is deterministic`：两次派生逐字节一致；
9. `corrupted or foreign stock ABL fails closed with abl_stock_mismatch`：翻 1 bit、短 1 字节、
   全 0 镜像全部 `abl_stock_mismatch`；
10. `deriveFromBootSlots picks the stock slot and rejects two non-stock slots`：abl_b stock、
    两槽 stock 优先 abl_a、两槽非 stock、缺槽；
11. `reference python candidate is structurally equivalent`（参考文件存在时运行）：参考候选
    `b5c0ce…` 结构自检通过、payload/FV/FFS/PH2 布局语义一致、PH1 SHA-384 与派生不同。

`EdlWriteSessionTest`：新增 `non-stock ABL fails closed after backup without programming`
（真实 `AblPatcher` 派生、虚拟设备；断言在备份后、任何 `<program>` 前中止、
`abl_stock_mismatch`、无 `abl-derived.bin`、回执 error、best-effort reset），并把原来的
“候选材料大小/SHA 校验”测试替换为 `empty loader aborts before opening the device`。其余
完整写入/回滚/自检/几何/序列号测试在注入 fake `AblDeriver` 后全部保持通过。

Fixture 处理：

- `build.sh` 从 `A5_STOCK_ABL_FIXTURE`（默认
  `dist/android/cp3-edl-read-20261201-172430/abl_a.bin`）复制到
  `workbench/android/app/build/test-fixtures/abl-stock.bin`；
- 该路径在 Gradle `build/` 目录内，已被 `.gitignore` 忽略；**专有 ABL 不提交 git**；
- fixture 缺失：build.sh 只警告，测试通过 JUnit assumption 跳过（已验证 11 skipped、exit 0）；
- fixture 存在但 SHA 不是 stock：build.sh 直接失败（防止用错镜像“测过”）。

## 12. 构建与产物（本机实测）

命令：

```bash
cd workbench/android
./build.sh
```

环境：JDK 21 / android-36 / build-tools 35.0.0 / Gradle 8.13 / AGP 8.13.2 / Kotlin 2.2.21，
离线依赖（`A5_GRADLE_OFFLINE=1`）。本回合不安装 APK、不连接设备。

| 项 | 值 |
|---|---|
| xz for Java | `app/libs/xz-1.10.jar`，168,569 B，SHA-256 `95c63c1a55b22dd6453890a419cc1a640f790bbf7d8ae82db1e30aefefb08888` |
| stock fixture | `c7e1b5c3…`，1,048,576 B（`app/build/test-fixtures/abl-stock.bin`） |
| JVM 测试 | **224 个，0 failures / 0 errors / 0 skipped**（AblPatcherTest 11） |
| APK | `dist/android/Action5Workbench-2026-12-01-ablderive.apk` |
| 大小 | **3,403,459 bytes（3323 KiB）** |
| SHA-256 | **`283cbd6d27d2dcf95dc3b28035293b49bcb20cd9faeac2f9ee4ece8179fa41b0`** |
| 可复现性 | 连续两次 `./build.sh` 得到同一 SHA-256（增量构建，实测一致） |
| 签名 | Android Debug（非发布签名，与 CP2–CP5B 相同） |
| APK 内 loader | 是，1,768,340 B，SHA-256 `b85fb0e6…` |
| APK 内候选 ABL | **否**（构建负检查通过） |
| APK 内 NOTICE | 是，`assets/edl/NOTICE-cp4.txt`（936 B，更新版） |
| dex | 含 `AblPatcher`、`LZMAInputStream`、`LZMAOutputStream`；无测试类残留 |
| 共享前端 | 使用 `dist/web-dist`（`index.html` sha256 `c32802a9…`），未改前端源 |
| aapt badging | `package=dev.action5.workbench`、`versionCode=20261201`、`versionName=2026-12-01`、`sdkVersion=26`、`targetSdkVersion=35`、`launchable-activity=.MainActivity` |

### 12.1 独立交叉验证（Python 参考解析器，本回合手动执行）

除了 JVM 测试，本回合用 JVM harness 把 `AblPatcher.derive(stock, "abl_a")` 的实际派生镜像导出
（`/tmp/ablwork/derived-kotlin.img`，SHA-256 `0c1f0f68…`），再用 **Python 参考工具
`abl_common.parse_image` 独立解析**，结果全部通过：

- FV header checksum valid、HeaderLength=72、FV 长度 204,800；
- FFS header checksum valid、size 157,522、state 0xF8、type 0x0B；
- LZMA header props 0x5D / dict 16 MiB / usize 528,584 / stream 157,474 B；
- 解压 payload SHA-256 = `70d12636…`（= reference patched payload），两处补丁字节
  `36008052` / `1f2003d5`；
- PH2 SHA-384(PH1) 条目唯一位于 offset 336，值 = 独立计算的
  `SHA-384(image[0x1000:0x33000]) = 6ec4bd3a…`；ECDSA 签名段仍在 PH2+0x1B0，与 stock 逐字节相同；
- `_find_elf_extent` 之后的 1 MiB 尾部全 0x00。

即：**Python 参考实现可以把 Android(XZ for Java) 的派生结果当成一个合法的 stock 风格 ABL
镜像重新解析**；两者只在 LZMA 流字节/PH1→PH2 hash 上不同。

复现提示：`app/libs/xz-1.10.jar` 需要随源码提供（本次未提交 git，lead 提交时请一并纳入；
校验和见上）。缺失时 build.sh 会在最前面给出下载 URL 并失败：
`https://repo1.maven.org/maven2/org/tukaani/xz/1.10/xz-1.10.jar`。

## 13. 真机验证步骤（由 lead 执行；本回合未做）

前置条件：

1. **设备当前 ABL 槽必须是 stock 基线**（`c7e1b5c3…`）。实验机如果之前被 CP4 写过
   `b5c0ce…` 候选，需先用既有 CP4 回执备份 / macOS `foundation/prep` 路线把 stock ABL 恢复
   到 `abl_a`（或 `abl_b`）再测；否则本实现会按设计返回 `abl_stock_mismatch`（这是 fail-closed
   的预期行为，不是 bug）。
2. 安装本地 APK（debug 签名），进入 9008，页面上允许 USB 授权；确认 `serial` 与设备一致。

建议步骤（保持 stock 回滚链路）：

1. 记录写入前两槽 SHA-256（会话回执备份即有条目）；
2. `POST /api/edl/write`：`{"confirm":"WRITE","serial":"…"}`；
3. 检查成功回执：`abl.derived=true`、`abl.source_sha256=c7e1b5c3…`、
   `abl.payload_sha256=70d12636…`、`abl.derived_sha256` 与 receipt 内一致、
   `abl.slots_written`/`slots_unchanged` 合理；
4. 会话目录取 `abl-derived.bin`，离线核对 1 MiB / SHA-256 / 结构（可用本机
   `AblPatcherTest` 同一断言或 macOS 参考工具解析）；
5. 设备 reset 后验证 root：`adb shell id` = `uid=0(root)`、`/proc/cmdline` 含
   `mp_state=engineering` 与 `androidboot.secure_debug=1`、关键服务 active（CP5A 路线）；
6. **保留 stock 回滚**：不要删除会话目录；确认 `abl_a.bin`/`abl_b.bin` 原字节仍在；若启动失败，
   用 9008 把原 stock 槽写回（CP4 回滚逻辑或 macOS 路线）；
7. 失败时记录错误码/消息：`abl_stock_mismatch`（基线不对，未写）、`edl_write_failed`（派生或
   写入失败，回滚语义同 CP4）。特别注意 **PH2 ECDSA 签名未重签** 的启动风险（§14）。

真机验证要回答的问题（本回合离线无法回答）：

- XBL 是否强制校验 PH2 的 ECDSA 签名？如果不强制，派生 ABL 是否正常引导并进入 engineering；
- 若强制/拒绝，错误表现（卡 boot、回 9008、还是回退到另一槽），以及如何用 stock 回滚；
- QCS8550 上 LZMA 编码耗时与 185 MiB 堆是否稳定（APK 已 `largeHeap`，并有内存软检查）。

## 14. 签名风险（必须真机确认）

- 派生镜像只重算 **SHA-384(PH1)** 哈希条目，**没有重签 PH2 ECDSA P-384 签名**（私钥不在
  host 上，仅凭离线文件无法生成）。签名覆盖 PH2[0, 0x1B0)，哈希表改变后签名必然不再匹配。
- reference 工具链（Python）构建的候选 `b5c0ce…` 同样是“哈希已更新、签名失效”的状态。此前
  社区/作者路线把“旧签名 ABL”刷进活动槽可以进入 engineering，说明 **XBL 可能不强制校验该
  签名**；但这依赖 XBL 版本与启动路径，不能离线断言。
- 若 XBL 强制校验：预期表现为拒绝启动该 ABL、回退到另一槽或停在 boot；此时由 lead 用 stock
  回滚恢复。
- 本文档不把“PH2 未重签但可用”当作结论；它是**待真机确认的风险项**。

## 15. 未验证事项 / 已知风险

1. **真机未验证**：本回合未连接设备/相机，未写任何分区；所有真机结论（root、cmdline、启动、
   签名是否被强制）都待 lead。
2. **输出与参考候选不逐字节相同**：LZMA 编码器不同导致派生 SHA / FFS checksum / PH2
   SHA-384 不同；结构语义已由测试验证，但不能把本机派生 SHA 当成“已验收候选”。
3. **内存/耗时**：编码器 ~185 MiB；已在 APK 开 `largeHeap` 并有软检查，但未在真机测峰值与耗时。
4. **跨固件未支持**：只接受 `c7e1b5c3…` stock；新固件需重新验证布局与补丁后更新基线。
5. **loader 随公开 APK 打包**：用户已明确同意；Qualcomm 签名材料的再分发许可风险由发布方承担，NOTICE 已声明。
6. **实验机前置状态**：若设备当前 ABL 已不是 stock，先恢复 stock 再验证；这是设计上的
   fail-closed 行为。
7. **`EdlWriteSessionTest` 的派生路径默认注入 fake deriver**：真实 `AblPatcher` 由
   `AblPatcherTest` 覆盖；真实写入由 lead 真机覆盖，三者合起来才算完整证据链。

## 16. 回滚方式（代码层）

本改动是纯源码/构建变更，未改任何已发布 APK。回滚：

```bash
cd /Users/raven/dev/action5_enhance
git checkout -- workbench/android          # 恢复 CP4 版本（本次改动未提交时）
rm -rf workbench/android/app/libs/xz-1.10.jar   # 若不需要自取改造
cd workbench/android && ./build.sh          # 重新构建 CP4 版本（需候选 ABL 本地文件 + A5_ABL_CANDIDATE）
```

设备层回滚与 CP4 相同：用会话回执里的 `abl_a.bin`/`abl_b.bin`/`devinfo.bin` 原字节按
`foundation/prep/edl.py` 或既有 CP4 回滚路线写回；**不要删除写入会话目录**。

## 17. 附：本回合证据位置

- APK：`dist/android/Action5Workbench-2026-12-01-ablderive.apk`（SHA-256 见 §12）
- 构建日志：`workbench/android/build/gradle-20261202-*.log`（含 xz jar、fixture、loader、APK
  自检、dex 检查输出）
- 单测结果：`workbench/android/app/build/test-results/testDebugUnitTest/TEST-*.xml`
- 派生结构常量来源：
  `action5/work/2026-11-30_abl_reverse/tools/out/candidates/cand_c_w22_minimal.meta.json`
- 参考解析/重建实现（离线对照，未在 Android 中调用）：
  `action5/work/2026-11-30_abl_reverse/tools/abl_common.py`、`abl_patch.py`
- stock fixture：`dist/android/cp3-edl-read-20261201-172430/abl_a.bin`（1 MiB，`c7e1b5c3…`）

---

## 真机验收回执（2026-12-02 11:32–11:45，实验机 0799FF23）

- 前置：两槽均为旧候选 `b5c0cebac4b685184f04387e462776d74bdabcc37e5d4793cf1f3ff1f1280734`；本机 `abl_a`/`abl_b` 不是 stock。
- App 使用设备自己历史的 EDL 只读备份 `edl-read-20261201-172430/abl_a.bin`（stock `c7e1b5c3…`）作为派生输入；这是**本机数据**，不是 APK 资产，也不是用户准备的文件。
- 写入会话 `edl-write-20261202-033227`：`source_slot=abl_a`、source `c7e1…`、payload `70d12636…`、derived `0c1f0f68d49755fc75315bf319af424dfa1875c7de4cd1a367e43d3154b11125`、LZMA 157,474 B；两槽写后回读均等于 derived，reset 已发送。
- 启动后 Root ADB 验收：`root=true`、`uid=0(root)`、`cmdline_ok=true`、`dji_system/dji_camera3/adbd` 均 active、boot_id `cf74d0ac-…`。
- 结论：**本机 XBL 接受 Android/Kotlin + XZ 现场派生的 ABL**，PH2 ECDSA 未重签没有阻止启动；仅对本实验机/本固件成立，不外推。
- 线材坑：相机 reset 后若普通线只枚举 USB 2（`max_packet_size=512`），App 的 `setInterface`/control transfer 会失败；换 USB 3 全功能线（`max_packet_size=1024`）后 Root 验收立即通过。页面已增加“拔深刷线 → 换普通 USB 3 数据线 → 唤醒/等待 → 验 Root”的步骤引导；验证失败提示换线。
- 真机操作没有写 userdata/devinfo（D1 已解锁，devinfo 前后 SHA 均 `68a2e0f4…`）；stock 备份仍保留在手机 App 的 `edl-backups/`。
