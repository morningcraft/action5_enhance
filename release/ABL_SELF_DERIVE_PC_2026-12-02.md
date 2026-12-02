# Workbench macOS 自研路线 ABL 自取改造（PC 端，2026-12-02）

日期：2026-12-02  
工作树：`/Users/raven/dev/action5_enhance`（基线 `b617ea0`；任务书写明的 `e094bcc` 之后一个文档提交）  
任务：共享任务 `task-13`（ABL 自取改造 2/2，PC/macOS 端）  
写作用域：`foundation/prep/**`、根 `tests/test_prep_*`（测试）、本文件  
关联（Android 端由另一子代理完成）：[ABL 自取改造 Android](ABL_SELF_DERIVE_2026-12-02.md) · [root 路线实施记录](WORKBENCH_ROOT_FLOW_IMPLEMENTATION.md) · [root 流程计划](WORKBENCH_ROOT_FLOW_PLAN_2026-12-01.md)

**本回合结论：离线实现与测试通过；本回合没有连接设备、没有执行 adb/EDL、没有写任何分区、没有重建 DMG。**
macOS Workbench 的 `self-built-engineering-2026-12-01` 路线不再要求用户准备
`self-built-abl-2026-11-30.img`：EDL 备份后从本机 stock `abl_a`（非 stock 时回退 `abl_b`）现场派生候选 ABL，再走原有的
两槽写入、回读、失败回滚和启动验证。本地材料只剩 Firehose loader（用户已同意本地打包）。
真机验证与 DMG 重建由 lead 执行，本文不声称真机通过。

## 0. 一句话差异

| | 改造前（CP5B） | 改造后（本回合） |
|---|---|---|
| 自研路线候选 ABL 来源 | 用户本地文件 `self-built-abl-2026-11-30.img`（固定 SHA `b5c0ce…`） | **EDL 两遍读取并核对 `abl_a`（非 stock 时 `abl_b`）后现场派生**（输入必须是固定 stock SHA `c7e1…`） |
| 自研路线必需材料 | 候选 ABL + loader（2 个文件） | **只有 loader**（1 个文件） |
| 回执中的 `abl_sha256` | 用户文件摘要 | 本次派生镜像摘要（`derived_sha256`） |
| 失败时机 | 材料校验在开设备前 | stock/派生校验在备份后、**任何 program 前** |
| legacy 路线 | 不变 | **不变**（仍用作者 ABL/devinfo 材料） |

## 1. 边界

允许：改 `foundation/prep/**`、Python 测试、本文档；跑离线单测、fixture 与浏览器模拟。  
禁止且本回合未做：设备/USB/EDL/adb 操作；改 `workbench/android/**`、`workbench/web`、
`workbench/contract.json`、`workbench/local-server.mjs`、`dist/**`、macOS App 构建脚本；
不声称真机通过；不把专有 ABL/loader 提交进 git。

## 2. 数据流（PC 端 `edl.run_unlock` 内）

```text
POST /api/prepare/unlock（legacy 或 self-built 路线）
  └─ bridge.command_unlock：确定路线 + 校验材料（自研路线只有 loader）
      └─ edl.run_unlock（单次 9008 会话）
          1. 预检查：自研路线只校验 loader；legacy 仍校验 ABL/devinfo
          2. Sahara 身份 + Firehose configure + 读 6 个主 GPT + 几何校验
          3. devinfo / abl_a / abl_b 各读两遍并比较后落盘备份
          4. ★ 自研路线：优先 origin['abl_a']，非 stock 时回退 origin['abl_b'] 调用 abl_derive.derive_abl()
               - 不是 stock c7e1… → 中止（此时还没有任何 program 命令）
               - 成功 → 会话目录写 abl-derived.img，回执记录 abl_derived
          5. D1：从备份 devinfo 生成/跳过（原逻辑不变）
          6. 空写自检 → 写 devinfo（若生成）→ 只写与派生 ABL 不同的 ABL 槽
          7. 成功 reset；失败按现有语义恢复已尝试槽 + devinfo，回滚失败保留 loader
```

派生发生在 `abl-derived` 阶段（回执 `stages` 中位于 `backup-verified` 之后、
`abl-program-attempt` 之前）。任何 program 命令（包括空写自检）都排在派生成功之后。

## 3. 材料只剩 loader

- `foundation/prep/routes.py`：`SELF_BUILT_MANIFEST.materials` 删除 `abl` 条目，只保留
  `RedMagicCommon_8Gen2_devprg`（SHA-256 `b85fb0e6…`，1,768,340 B）。
- `foundation/prep/manifests/self-built-engineering-2026-12-01.json` 同步为 loader-only。
- `foundation/prep/images.py`：自研路线 `required = [loader]`；`status()` 的
  `required`/`missing`/`mismatched`/`ready` 只反映 loader，缺少 ABL 文件不会再让页面
  显示“未就绪”。目录里遗留的旧候选文件会被忽略（不要求、不校验、不计入 hashes）。
- legacy 路线与 `DEFAULT_MANIFEST` 完全不变（作者 ABL、devinfo 覆盖、userdata 语义保持）。
- 路线 API（`routes.list_routes()` / `route_info()` 字段）返回 shape 未改；`images.status`
  返回 shape 未改（`hashes` 中现在只有 loader 一项）。

## 4. stock 基线（唯一允许的输入）

| 项 | 值 |
|---|---|
| 输入 | 本机 `abl_a`（非 stock 时 `abl_b`）的 1 MiB 分区读回（两遍一致） |
| 大小 | 1,048,576 bytes（256 × 4096） |
| SHA-256 | `c7e1b5c33a4ef860e5f8085cba5340694c93f1a56b79b25a667a5a1a296cb469` |
| stock 解压 payload SHA-256 | `19e7e3c2f9ff464a3896d0747cc188d5b82171c8e8e171e12adf289d558a1f70` |
| ELF 逻辑长度 | 212,792 B（`0x33F38`），之后到 1 MiB 为 `0x00` padding |
| 本机 fixture | `dist/android/cp3-edl-read-20261201-172430/abl_a.bin`（CP3 真机只读读回；git-ignored，不提交） |

只认完整分区 SHA-256，没有“相近 offset 猜测”。其他固件版本、被写过候选的槽、截断/全 0/全 FF
读回都会 fail-closed：

```text
ABL 不是本路线支持的 stock 基线
```

PC 端与 Android 端一致：优先 `abl_a`，非 stock 时回退 `abl_b`，并在回执记录 `source_slot`。因此如果设备两槽都被写过候选 ABL
（例如两槽仍是 `b5c0ce…`），本路线会按设计拒绝并提示恢复 stock，而不是悄悄改用另一个槽。
Android 端当前实现允许“`abl_a` 非 stock 时回退 `abl_b`”，见 §10 的跨端说明；两侧共享字节
契约（stock 摘要、payload 摘要、补丁），不共享运行时代码。

## 5. 派生实现

新增 `foundation/prep/abl_derive.py` 与自包含目录 `foundation/prep/abl/`：

```text
foundation/prep/abl_derive.py        # 入口：校验 stock -> 补丁 -> 重建 -> 自检 -> 元数据
foundation/prep/abl/__init__.py
foundation/prep/abl/abl_common.py    # ELF/FV/FFS/LZMA/PE 解析与 FV/FFS/PH2 重建原语
foundation/prep/abl/abl_patch.py     # 按 spec 应用补丁（含 old_hex 锚点校验）
foundation/prep/abl/specs/cand_c_w22_minimal.json  # 固定 spec + payload/stock 摘要
```

源码已复制进本仓，**不再引用 `action_reverse` 或任何 `/Users/…` 绝对路径**（有测试扫描）；
打包后自包含。`abl_common.py`/`abl_patch.py` 的算法与离线研究仓参考实现一致，只把
`TOOLING.md` 等外部路径说明改成本地描述，并给 spec 补了 `old_hex` 锚点与
`expected.patched_payload_sha256` 固定值。

### 5.1 两条补丁（解压后 payload，PE RVA → 文件 offset）

| # | PE RVA | payload offset | 原字节 | 新字节 | 语义 |
|---|---|---|---|---|---|
| 0 | `0x4a5e4` | 304,796（`0x4A69C`） | `3601082a` | `36008052` | `orr w22,w9,w8` → `mov w22,#1`（复现 author ABL 运行时状态） |
| 1 | `0x4a5f4` | 304,812（`0x4A6AC`） | `a8010034` | `1f2003d5` | `cbz w8,#0x4a628` → `NOP`（无条件走 engineering 分支） |

patched payload SHA-256 固定为
`70d1263682c7c2c3bc0792132b1375c0e4c609fb058e4e867d3544044cb940ec`（528,584 B）；
spec 与代码常量交叉校验，任何漂移都会拒绝。

### 5.2 LZMA / FV / FFS / PH2

- payload 变化后使用本机 Python `lzma`（liblzma）重新压缩为 `.lzma`（LZMA1，props `0x5D`、
  dict 16 MiB、lc=3/lp=0/pb=2、FORMAT_ALONE 风格 header）；压缩器实现差异导致流长可与参考
  略有不同（本机 157,399 B，相对 stock +21 B），所以 **1 MiB 输出摘要不是跨主机契约**。
- 重建 GUIDed section（`ee4e5898-3914-4259-9d6e-dc7bd79403cf`）、FFS header（size/状态/
  header checksum/`0xAA` file checksum）、FV header 16-bit checksum 与空闲 `0xFF` 区。
- PH2 用 `SHA-384(old PH1)` 定位 48 B 哈希条目（stock 唯一位置 336），替换为
  `SHA-384(new PH1)`；ECDSA 签名/证书区逐字节保留（无法重签）。
- 输出正好 1 MiB，`0x33F38` 之后必须与 stock 一样全 `0x00`。

### 5.3 输出自检（任何一项失败都中止写入）

重新解析派生镜像并断言：解压 payload == patched payload 且 SHA 为 `70d126…`；FV header /
FFS header checksum 有效；FV 长度未变；两条补丁字节存在；PH2 含新 `SHA-384(PH1)`（且
`hash_updated=True`）；尾部 padding 与 stock 一致且全 0；总长 1 MiB。

### 5.4 本机实测派生值（stock fixture 上）

| 项 | 值 |
|---|---|
| source SHA-256 | `c7e1b5c33a4ef860e5f8085cba5340694c93f1a56b79b25a667a5a1a296cb469` |
| patched payload SHA-256 | `70d1263682c7c2c3bc0792132b1375c0e4c609fb058e4e867d3544044cb940ec` |
| derived（1 MiB）SHA-256 | `b5c0cebac4b685184f04387e462776d74bdabcc37e5d4793cf1f3ff1f1280734` |
| LZMA 流大小 | 157,399 B（stock 157,378 B） |
| FV header checksum | `0xD33D`（valid） |
| FFS header checksum | `0x52`（valid） |
| SHA-384(新 PH1) | `23ef3ddf7d92c8df093e1d8ddbb3760614a09eb31a7e6f41d4210ecce520ef29401939050cf993595ae9edf3b67522d0` |

本机（Python 3.14.3 + 系统 liblzma）派生结果恰好与历史参考候选 `b5c0ce…` 逐字节相同，
但代码/测试**不要求逐字节相同**，只把 patched payload SHA 与结构自检作为契约；回执里
`matches_reference_candidate` 只是参考信息。

## 6. 回执变化（只新增，不改旧字段）

`receipt.json` 新增 `abl_derived`（本机真实 fixture 会话示例，节选）：

```json
{
  "route": "self-built-engineering-2026-12-01",
  "abl_sha256": "b5c0ce…",
  "abl_hashes": {"abl_a": "c7e1…", "abl_b": "c7e1…"},
  "abl_derived": {"source_slot": "abl_a", ...},
  "abl_derived": {
    "source_sha256": "c7e1…",
    "stock_payload_sha256": "19e7e3c2…",
    "payload_sha256": "70d126…",
    "derived_sha256": "b5c0ce…",
    "derived_bytes": 1048576,
    "payload_bytes": 528584,
    "compression": {"mode": "liblzma-recompress", "lzma_stream_size": 157399, "delta": 21},
    "auth": {"mode": "update", "hash_updated": true, "hash_entries_updated": [336],
             "sha384_ph1": "23ef…", "signature_valid": false},
    "patches": [{"index": 0, "offset": 304796, "old_hex": "3601082a",
                 "new_hex": "36008052", "...": "..."},
                {"index": 1, "offset": 304812, "old_hex": "a8010034",
                 "new_hex": "1f2003d5", "...": "..."}],
    "checks": {"size_1mib": true, "payload_roundtrip": true, "fv_checksum": true,
               "ffs_header_checksum": true, "ph2_hash_updated": true,
               "partition_tail_zero": true, "patched_bytes_present": true},
    "matches_reference_candidate": true
  }
}
```

会话目录新增 `abl-derived.img`（派生 1 MiB 镜像，写入前落盘留证）；ABL 写入仍记录在
`writes.abl_a`/`writes.abl_b`，摘要 = `derived_sha256`。`materials` 回执中只有 loader。
`bridge.preparation_result()`、unlock/status 等 API 字段 shape 不变（`abl_sha256` 现在是派生摘要）。

## 7. 失败语义与回滚

| 条件 | 行为 | 设备状态 |
|---|---|---|
| stock 大小/SHA 不是 `c7e1…`（含截断、全 0、已写候选） | 备份后、任何 program 前中止，错误消息 `ABL 不是本路线支持的 stock 基线` | 只读备份已落盘；无 program；按现有语义不 reset（保留 loader） |
| spec 漂移 / 补丁锚点不符 / 结构自检失败 / LZMA 异常 | 同上（`ABL 派生失败: …`） | 同上 |
| loader 缺失或摘要变化 | 打开设备前中止 | 不接触设备 |
| 派生成功但后续写 devinfo/ABL 失败 | 按现有语义恢复所有已尝试 ABL 槽 + devinfo（写入前已标记 attempt） | 回滚失败保留 loader，不自动 reset |
| 已写过但回读失败 | 同 CP5B（先记录 attempt 再 program） | 同上 |

失败回执仍写 `error`、`stages`、`abl_attempts`；派生失败时会话目录没有 `abl-derived.img`，
`abl_derived` 不出现。现有自检/回读/回滚代码没有改动，只把“ABL 材料”换成了“派生结果文件”。

桥接层（`bridge.py`）的书签失败兜底也同步更新：self-built 会话不再靠 material ABL 摘要证明，
而是要求回执 `abl_derived` 满足“来源 == 本次两遍读的 `source_slot` 摘要、payload == `70d126…`、
两条 4 字节补丁、`abl_sha256 == derived_sha256`”，再核对两槽 write/no-op 证明；legacy 路线
的证明逻辑保持不变。`restore.py` 把 self-built 会话的派生摘要加入“已知工程 ABL”集合，
防止原厂恢复时把派生候选误当 stock 来源。

## 8. 测试

新增/更新测试：

- `tests/test_prep_abl_derive.py`（新增）：spec 固定值、spec 漂移拒绝、`old_hex` 锚点、
  工具源码无外部绝对路径/无二进制；stock 大小/SHA fail-closed；真实 fixture 派生
  （payload/结构/FV/FFS/PH2/1 MiB/padding/确定性/输入不变/派生结果不能再次当 stock）。
  没有本机 fixture 时真实派生用例 skip（不提交专有 ABL）。
- `tests/test_prep_root_route.py`（重写为新契约）：自研路线只需 loader、遗留候选文件被忽略、
  loader 缺失/摘要不符仍阻止就绪；非 stock 在 program 前中止；真实 stock 派生写入两槽并记录
  回执；已解锁 devinfo 跳过；部分 ABL 写入失败恢复 devinfo + 两槽。
- `tests/test_prep_bridge.py`、`tests/test_prep_usb.py`：自研路线材料改为 loader-only；
  离线 fixture 派生替身；prep 目录 payload 守卫允许 `abl/`（仅 `.py`/`.json`，无镜像）。
- `tests/workbench_root_browser.mjs`：改为等待 loader 摘要（页面候选 ABL 文案的更新属于
  `workbench/web`，见 §11）。

本机结果（2026-12-02）：

| 套件 | 命令 | 结果 |
|---|---|---|
| Prep Python | `PYTHONPATH=tests python3 -B -m unittest discover -s tests -p 'test_prep*.py'` | **247 项通过**（改造前 236） |
| 反例/边界 | 同上（含新增 fail-closed、回滚、fixture skip 路径） | 通过 |
| Prep HTTP | `node --test tests/workbench_prep_http.test.mjs` | 5 通过 |
| Prep 进程 | `node --test tests/workbench_prep_process.test.mjs` | 11 通过 |
| 合约/前端哈希 | `node --test tests/test_contract.mjs tests/test_web_dist.mjs` | 2 通过 |
| 浏览器（离线 fixture） | `A5_PLAYWRIGHT=… node tests/workbench_root_browser.mjs` | PASS（自研路线 fixture 完成 unlock + verify-boot） |
| 浏览器（legacy/EDL） | `workbench_edl_browser.mjs`、`workbench_direct_edl_browser.mjs`、`workbench_session_browser.mjs` | PASS |

本地 fixture 派生命令与输出（可复现）：

```sh
python3 -B foundation/prep/abl_derive.py \
  --stock dist/android/cp3-edl-read-20261201-172430/abl_a.bin \
  --out /tmp/abl-derived.img --meta /tmp/abl-derived.meta.json
# source_sha256  = c7e1b5c3…
# payload_sha256 = 70d12636…
# derived_sha256 = b5c0ceba…（本机 liblzma；不是逐字节契约）
```

说明：全量 `unittest discover` 仍有与本改动无关的目标机/native-SDK 环境失败
（`test_target_*`、`test_native_*`、`test_lifecycle` 等，需要 Developer/Zig/签名候选环境，
且这些模块不 import `foundation/prep`）；Prep 相关套件与浏览器套件全绿。

## 9. 真机验证步骤（由 lead 执行；本回合未做）

前置：

1. 实验机两槽 ABL 必须是 stock `c7e1…`（若之前被写过 `b5c0ce…`，先用既有会话回执/原厂
   恢复把 stock 写回；否则 PC 端会按设计返回 `ABL 不是本路线支持的 stock 基线`）。
2. 本地材料目录（`A5_IMAGES_DIR`）只放 loader `RedMagicCommon_8Gen2_devprg`
   （SHA-256 `b85fb0e6…`）；页面自研路线应显示就绪、`required` 只有 loader、没有候选 ABL 缺项。
3. 用当前源码启动 Workbench，使用新打印的 `127.0.0.1` 地址打开页面（页面/token/服务同一实例）。

步骤：

1. 页面选择 `self-built-engineering-2026-12-01`（legacy 仍为默认），普通 USB 确认序列号；
2. 进入 9008，确认 USB 状态为 `9008/EDL`，点解锁；
3. 检查会话回执：`abl_derived.source_sha256=c7e1…`、
   `payload_sha256=70d126…`、`derived_sha256` 与 `writes.abl_a/abl_b` 一致、
   `patches` 两条 offset 304796/304812、`materials` 只有 loader；
4. 取会话目录 `abl-derived.img`，核对 1 MiB、SHA = `derived_sha256`、结构自检字段全 true；
5. 换普通线启动，`verify-boot`：`uid=0(root)`、`/proc/cmdline` 含
   `mp_state=engineering` 与 `androidboot.secure_debug=1`、四个原厂服务 active；
6. 做一次**会话回滚预览 + 确认**，确认两槽与 devinfo 回到 stock/锁定态；保留会话目录；
7. 失败时记录错误文本/阶段：`ABL 不是本路线支持的 stock 基线` 表示未写任何分区；
   写入阶段失败按 `abl_rollback_*`/`devinfo_rollback` 判断回滚是否完成。

通过判据：冷启动 root + cmdline 正确 + 回滚到 stock 可正常启动 + 回执含派生/写入/启动证据。
本文不预先声称这些结果。

## 10. 跨固件边界与签名风险

- **跨固件不支持**：只接受完整 stock SHA `c7e1…`。两条补丁的 PE RVA、FV/FFS/LZMA 布局、
  PH2 hash 条目位置都绑定这一构建；其他固件静默变砖风险不可接受，必须重新做离线基线。
- **ECDSA 未重签**：派生镜像只更新 PH2 内的 `SHA-384(PH1)` 哈希条目，PH2 的 ECDSA P-384
  签名覆盖的哈希表已变化，签名必然失效且离线无法重签。实验机社区路线此前成功进入
  engineering，说明该机/XBL 组合可能不强制校验，但这是待 lead 真机确认的风险，不能写成结论。
  若 XBL 强制校验：预期拒绝该 ABL / 回退另一槽 / 停 boot；用会话回执的 stock 备份回滚。
- **跨端一致性**：Android 端（[ABL_SELF_DERIVE_2026-12-02.md](ABL_SELF_DERIVE_2026-12-02.md)）
  使用同一 stock 摘要、同一 patched payload 摘要、同一两条补丁，但 LZMA 编码器是 XZ for Java，
  所以 Android 派生镜像 SHA、FFS checksum、`SHA-384(PH1)` 与 PC 不同，属预期；两侧都以
  `payload_sha256=70d126…` 作为稳定契约。
- **行为差异（需 lead 裁决是否对齐）**：PC 端固定用 `abl_a` 派生；Android 端允许在 `abl_a`
  非 stock 时回退 `abl_b`。正常“两槽都 stock”的流程两侧一致。PC 的 fail-closed 选择是为了
  避免混合槽状态下猜测来源；如果 lead 希望两端完全一致，可在后续把 PC 改为“`abl_a` 优先、
  `abl_b` 回退”，但这会改变失败语义，需要单独测试。

## 11. 发布/DMG 重建待办（lead，本回合未做）

本回合只改源码与下表中的测试/文档；DMG/APK/公开包均未重建。打包相关（均在本人写作用域外）：

1. **`workbench/macos/build.sh` 的厂商材料负检查需要先改**：`build.sh` 第 304/386 行用
   `find "$RES" … -name 'abl*' …` 检查“不应随包发布的镜像/ABL”。新增的
   `foundation/prep/abl/` 目录及 `abl_common.py` 等文件名以 `abl` 开头，会被该守卫误判为
   材料，导致 DMG 构建失败。建议把守卫限定到真正的材料名/扩展名（例如
   `-name 'abl*.img' -o -name 'abl*.bin' -o -name 'abl*.elf'`，或只扫描 `dist/`、`runtime/`、
    `workbench/android` 资产目录），并显式排除 `foundation/prep` 源码。
2. **`tools/build-candidate.py` 的 `CORE_HOST`** 需加入新文件（源码快照会漏）：
   `foundation/prep/abl_derive.py`、
   `foundation/prep/abl/__init__.py`、`foundation/prep/abl/abl_common.py`、
   `foundation/prep/abl/abl_patch.py`、
   `foundation/prep/abl/specs/cand_c_w22_minimal.json`。
   `foundation/` 本身在 DMG 的 `rsync` 中是整目录复制的，但候选源码清单用的是显式 allowlist。
3. **`RELEASE_ALLOWLIST.csv`** 同样补上述 5 个文件（许可标 `GPL-3.0-or-later`，与
   `foundation/prep` 其它实现一致；spec JSON 为同一许可下的身份元数据），否则发布审计/源码
   包会缺失。
4. **`workbench/QUICKSTART.md`** 第 13 行仍写“自研路线需要 `self-built-abl-2026-11-30.img`
   和 loader 两个文件”，需改为“自研路线只需 loader；候选 ABL 在 EDL 备份后从本机 stock 派生”。
5. **`workbench/web/app.js`** 第 371–372 行仍从 `materials.hashes` 取 `abl` 摘要；自研路线现在
   没有 ABL 材料，页面会显示“候选 ABL：等待材料状态”。建议改为静态文案
   “候选 ABL：EDL 备份后从本机 stock 现场派生（payload SHA 70d126…）”，或在 status 中增加
   只读派生契约字段后再展示。`tests/workbench_root_browser.mjs` 已改为等待 loader 文案，
   web 文案更新后可再补一条“现场派生”断言。
6. **真机写入前**：按 §9 恢复 stock 两槽；首次写入建议先用既有回执备份，确认回滚链路可用。

## 12. 代码回滚

```sh
cd /Users/raven/dev/action5_enhance
git checkout -- foundation/prep tests/test_prep_bridge.py tests/test_prep_root_route.py \
  tests/test_prep_usb.py tests/workbench_root_browser.mjs
rm -rf foundation/prep/abl foundation/prep/abl_derive.py tests/test_prep_abl_derive.py
rm -f release/ABL_SELF_DERIVE_PC_2026-12-02.md
```

设备层回滚不因本改动变化：用会话回执的 `abl_a.bin`/`abl_b.bin`/`devinfo.bin` 原字节走
`restore --mode session`（或原厂恢复），不要删除写入会话目录。

## 13. 证据位置

- 代码：`foundation/prep/abl_derive.py`、`foundation/prep/abl/**`、`foundation/prep/edl.py`、
  `foundation/prep/images.py`、`foundation/prep/routes.py`、`foundation/prep/bridge.py`、
  `foundation/prep/fixture_bridge.py`、`foundation/prep/restore.py`
- 测试：`tests/test_prep_abl_derive.py`、`tests/test_prep_root_route.py`、
  `tests/test_prep_bridge.py`、`tests/test_prep_usb.py`、`tests/workbench_root_browser.mjs`
- stock fixture：`dist/android/cp3-edl-read-20261201-172430/abl_a.bin`（`c7e1…`，git-ignored）
- 参考实现（离线对照，未在运行时引用）：action_reverse 工作目录
  `action5/work/2026-11-30_abl_reverse/tools/{abl_common.py,abl_patch.py}` 与
  `specs/cand_c_w22_minimal.json`、`out/candidates/cand_c_w22_minimal.meta.json`
- Android 端记录：[ABL_SELF_DERIVE_2026-12-02.md](ABL_SELF_DERIVE_2026-12-02.md)


---

## DMG 内置 EDL 依赖

macOS DMG 的 Python 3.12 runtime 现在内置 edlclient 3.62 + colorama 0.4.6（GPL-3.0 / BSD-3-Clause，源码 tar 在 `third_party/python/`，许可文本在 `runtime/licenses/`），构建时做导入检查；用户无需外部 Python/`edlclient`。

## Android 真机回执（供 PC 对照）

2026-12-02 11:32，Android 端在实验机 `0799FF23` 上用本机 stock 备份（`c7e1…`）现场派生 `0c1f0f68…`，写两槽并回读；reset 后 Root 验收通过（uid=0、cmdline 符合、三个服务 active）。这证明同一套派生语义（payload `70d126…`、两条补丁、FV/FFS/PH2）在该固件上可被 XBL 接受。PC 端真机写入仍待相机接 Mac 深刷线后执行；Python 派生与本机 fixture 已离线通过。
