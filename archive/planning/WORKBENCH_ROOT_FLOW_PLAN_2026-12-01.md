# Workbench 自研 ABL root 流程实施计划（2026-12-01）

> 目标：把已在实验机 0799FF23 验证的“D1 最小 devinfo + 自研原厂 ABL 候选 + 原厂 stock system”root 组合，做成 Workbench 可操作、可验收、可回滚的流程，之后再用第二台 A5 真机复验。
>
> 本文是实施计划，不是已完成记录。当前设备实验状态与证据见：
> - `action5/notes/evidence/2026-11-30_overnight_root_reverse/REPORT.md`
> - `action5/notes/evidence/2026-11-30_overnight_root_reverse/D1_MINIMAL_DEVINFO_SUCCESS.md`
> - `action5/notes/evidence/2026-11-30_overnight_root_reverse/candidate_c_root/RESULT.md`
>
> 本文中的“实施方”指代码实现会话；“设备验收方”指真正连接相机、执行 EDL/ADB 的操作者。两者必须分离，见 §0。

## 0. 实施边界（必须先读）

本计划把工作明确分为两类，不能混在一起：

### 代码实施（不连接相机）

允许：

- 修改 Workbench 源码、测试、文档；
- 运行离线单元测试、fixture、浏览器测试；
- 读取仓库内已有的镜像/哈希/证据；
- 生成 manifest、fixture、测试向量。

禁止：

- 打开 9008/EDL 会话；
- 对相机执行 `adb`、`fastboot`、写分区、重启；
- 自动执行 `usbmuxd`/`sudo` 等主机操作；
- 声称“真机已验证”。

### 设备验收（单独会话）

只由设备验收方执行：

- 9008 连接；
- EDL 备份/写入/回读；
- 冷启动；
- root/服务/cmdline 验收；
- 回滚。

代码实施会话不得因“计划包含 root”而执行设备操作；所有硬件动作留在设备验收会话。

### 不进入本次范围

- 改 userdata；
- 改 system_b（作为后备路线保留，不在主流程）；
- fastboot 解锁流程；
- 公开发布签名/上传；
- 跨固件适配。

## 1. 当前已验证的 root 组合

### 1.1 材料

| 角色 | 文件 | SHA-256 | 大小 |
|---|---|---|---|
| 自研 ABL 候选 | `cand_c_w22_minimal-1MiB.img` | `b5c0cebac4b685184f04387e462776d74bdabcc37e5d4793cf1f3ff1f1280734` | 1,048,576 |
| 正确 Firehose loader | `RedMagicCommon_8Gen2_devprg` | `b85fb0e651f88f12e3c9b7b56c0f7229449c410f87fc20c6bc35698516383297` | 1,768,340 |
| 原厂 stock ABL（回滚） | `abl_a.bin` | `c7e1b5c33a4ef860e5f8085cba5340694c93f1a56b79b25a667a5a1a296cb469` | 1,048,576 |
| 作者 ABL（旧回滚/参考） | `abl-factory.img` | `658af73f3319af4c07c733fe6ad184f68c299b678819815bbdacbaaff3b12466` | 1,048,576 |
| 锁定 devinfo baseline（回滚） | 本机备份 | `143869c499a7e878...`（完整哈希以本机备份为准） | 4,096 |
| D1 最小解锁（本次验证用） | `devinfo-minimal-unlocked.bin` | `68a2e0f4a665a739e38418b5384c1b8f8c942c067d64fb150854d489ed15862d` | 4,096 |

> 作者的 `658af...` 和 `add665...` 只作旧路线/回滚参考，不再作为新流程的必需材料。
> D1 不再作为固定分发文件；必须由 Workbench 从**本机锁定 devinfo 备份**生成。

### 1.2 已验证行为

实验机 0799FF23 已完成两次冷启动：

- `abl_a` / `abl_b` = 自研 ABL 候选 `b5c0...`
- `devinfo` = D1 `68a2e0f4...`
- `boot_hsusb_comp` = 8008
- 无自定义 rootfs service
- `uid=0(root)`
- cmdline：
  - `mp_state=engineering`
  - `androidboot.secure_debug=1`
  - `androidboot.access_control=1`
- 服务：
  - `dji_system`
  - `dji_camera3`
  - `adbd`
  - `usb`
  全部 active

### 1.3 已验证的 root 机制（背景）

- 作者 ABL 是旧官方构建，不是人为 root 补丁。
- 旧 ABL boot-info 上限 `0x120`，原厂 stock `0x144`；当前 XBL blob 在 `[0x128,0x144]`，旧 ABL 长度检查失败后走 engineering 兜底。
- 原厂 ABL 用两条指令即可复刻：
  - `VA 0x4a5e4`: `orr w22,w9,w8` → `mov w22,#1`
  - `VA 0x4a5f4`: `cbz w8,factory` → `nop`
- 候选 ABL 的 PH2 ECDSA 签名未重签；实验机实测 XBL 未强制校验（本机/本配置）。跨固件/跨版本必须重新判断，不能默认成立。

## 2. Workbench 现状盘点

基线：`/Users/raven/dev/action5_enhance`，分支 `fix/workbench-edl-safe-flow`，HEAD `fc6819a`。

### 2.1 已经具备

| 能力 | 现状 |
|---|---|
| GPT 读取 | ✅ `foundation/prep/edl.py` |
| devinfo/ABL 两槽备份 | ✅ 每个读两遍并比对 |
| 空写自检 | ✅ `self_test` |
| 写后回读 | ✅ `write_verified` |
| ABL 两槽判断 | ✅ `plan_abl` 比较 a/b，不假设活动槽 |
| 失败恢复所有已尝试 ABL 槽 | ✅ `fc6819a` |
| 默认保留 userdata | ✅ |
| 写后启动验证 | ✅ `boot.py` 120s、同机 USB/ADB 绑定、root/四服务 |
| 会话回滚/原厂恢复 | ✅ `restore.py` |
| 操作回执 | ✅ `receipt.json` |
| 主机依赖探测 | ✅ `bridge.py` |

### 2.2 与本 root 路线不匹配

| 问题 | 证据 | 影响 |
|---|---|---|
| 默认 ABL 是作者 ABL `658af...` | `foundation/prep/images.py` `DEFAULT_MANIFEST` | 默认流程写作者 ABL，不是自研候选 |
| 默认 devinfo 是作者 devinfo `add665...` | 同上 | 不是 D1 自生成；存在身份/来源问题 |
| 默认 loader 是 `789c...` | 同上 | 实测 macOS 多次 configure timeout；正确为 `b85f...` |
| devinfo 自动生成未实现 | `edl.py` `devinfo generation contract is pending` | 必须用户提供固定文件，不能从本机 baseline 生成 |
| 材料目录没有 UI | 只有 `A5_IMAGES_DIR`/`A5_PREP_MANIFEST` 环境变量 | 普通用户无法在页面选择路线 |
| 没有 USB 900e/授权状态 | `workbench/web/index.html` 只有静态“重插”提示 | 相机重启/授权弹窗/900e 会被误判 |
| boot 不检查 cmdline | `boot.py` 只查 root/服务 | 不能证明 engineering/secure_debug |
| 失败后 devinfo 不回滚 | `edl.py` 失败只回滚 ABL 尝试槽 | 写 devinfo 后 ABL 失败会留下解锁 devinfo |

## 3. 目标设计

### 3.1 路线模型

新增一个显式路线，不覆盖旧默认：

```json
{
  "schema": 1,
  "route": "self-built-engineering-2026-12-01",
  "model": "qcs8550_ac204",
  "baseline": "ac204-b4deabe-5.15.123-ab602",
  "devinfo": {
    "mode": "minimal-unlock",
    "bytes": 4096,
    "sectors": 1,
    "patch": {"0x10": 1, "0x18": 1}
  },
  "materials": {
    "abl": {
      "file": "self-built-abl-2026-11-30.img",
      "sha256": "b5c0cebac4b685184f04387e462776d74bdabcc37e5d4793cf1f3ff1f1280734",
      "bytes": 1048576,
      "partition": "abl",
      "sectors": 256
    },
    "loader": {
      "file": "RedMagicCommon_8Gen2_devprg",
      "sha256": "b85fb0e651f88f12e3c9b7b56c0f7229449c410f87fc20c6bc35698516383297",
      "bytes": 1768340,
      "partition": null
    }
  }
}
```

要求：

- 旧作者路线保留，不强行改默认；
- 新路线必须显式选择；
- 新路线不需要 `devinfo_unlocked.bin` 材料；
- 新路线仍然需要 `ABL` 和 `loader` 两个文件；
- 所有文件固定 SHA-256，选择后再次校验。

### 3.2 D1 生成

在 `edl.run_unlock` 中，备份 devinfo 后生成：

1. 读取 `origin['devinfo']`（4096B，两遍一致）；
2. 校验 `ANDROID-BOOT!`；
3. 读取 `byte[0x10]`、`byte[0x18]`：
   - 都为 0：生成副本，置 1，SHA 记录，写入；
   - 都已为 1：跳过写入，记录 `already-unlocked`；
   - 其他值：中止，不写入；
4. 只允许两个字节变化；
5. 写后回读；
6. 后续任何 ABL 失败时，恢复原始 devinfo（当前缺失）。

### 3.3 ABL 写入

复用现有 `plan_abl`：

- 当前 a/b 与自研候选比较；
- 只写不同槽；
- 两槽都不同时写两槽；
- 每个槽写前备份、写后回读；
- 失败恢复所有已尝试槽。

### 3.4 启动验证

在现有 `verify-boot` 上增加：

- `cat /proc/cmdline`；
- 要求包含：
  - `mp_state=engineering`
  - `androidboot.secure_debug=1`
- 保留：
  - 同机 USB/ADB 绑定；
  - `uid=0(root)`；
  - 四服务 active；
- 失败时区分：
  - 无 USB；
  - USB 普通但 ADB 未就绪；
  - 900e；
  - ADB 有但非 root；
  - root 但 cmdline 不对。

### 3.5 USB 状态机

新增主机侧只读分类，不执行 sudo、不写设备：

| 状态 | 识别 | UI 提示 |
|---|---|---|
| `adb-ready` | adb device | 继续 |
| `fastboot-ready` | fastboot device | 不在本流程使用 |
| `dji-normal-no-adb` | `2ca3:0025` 存在但无 ADB | 检查 macOS USB 授权弹窗、拔插、换线/换口 |
| `edl-9008` | `05c6:9008` | 可准备 EDL |
| `qdl-900e` | `05c6:900e` | 不是正常相机，断电长按电源 10–20 秒 |
| `absent` | 无匹配 USB | 检查线/口/相机开机/授权 |
| `usb-other` | 其他 USB 设备 | 不动作 |

实现要求：

- `ioreg -a -p IOUSB -r -c IOUSBHostDevice -d 1` 使用 plist 解析；
- 文本 fallback；
- `adb devices -l` 解析 `parts[1] == 'device'`；
- `fastboot devices` 解析 `parts[1] == 'fastboot'`；
- macOS 授权提示：检查 `tccd`/`usbmuxd` 日志近 2 分钟，包含 `USB/accessory/author/denied` 时提示“请点允许”；
- 不调用 `sudo killall`；只提示用户或设备验收方处理。

### 3.6 UI

新增“设备准备”面板子区：

- 当前路线：自研 root / 旧工程路线；
- 材料状态：ABL/loader hash、D1 生成模式；
- USB 状态条：`adb-ready` / `dji-normal-no-adb` / `edl-9008` / `qdl-900e` / `absent`；
- 相机重启后自动轮询，显示“等待 USB 枚举”；
- `verify-boot` 失败时显示下一步，不自动重写；
- 候选 ABL hash、D1 生成结果、cmdline 结果写入回执；
- 不增加任意文件选择器绕过 SHA 校验；
- 材料目录仍由本地启动参数/环境变量提供，页面只读展示，或由本地配置页显式选择并交给后端验证。

### 3.7 API

新增/扩展：

- `GET /api/prepare`：包含 `route`、`materials`、`usb_state`；
- `GET /api/prepare/usb-state`：只读状态；
- `POST /api/prepare/route`：选择已允许的本地路线（需本地会话，不接受任意路径）；
- `POST /api/prepare/unlock`：返回 `devinfo_generated`、`devinfo_sha256`、`abl_sha256`、`cmdline`；
- `POST /api/prepare/verify-boot`：返回 cmdline/root/services 与失败分类。

### 3.8 回滚

- ABL：恢复本次会话备份的两槽；
- devinfo：如果本次写入过，恢复本次原始备份；
- 失败时不再只回滚 ABL；
- `restore` 仍区分“会话回滚”和“原厂恢复”；
- 回执必须记录所有实际写入和目标哈希。

## 4. 实施顺序

### 工作包 1：路线与材料（离线）

修改：

- `foundation/prep/images.py`
- 新增路线 manifest 编译/解析
- `foundation/prep/bridge.py`
- `workbench/local-server.mjs`
- `workbench/web/index.html`
- `workbench/web/app.js`
- `workbench/web/style.css`

验收：

- 旧默认路线仍可用；
- 新路线只有在材料目录/清单匹配时显示 ready；
- 材料缺失/hash 不符时按钮禁用并显示原因；
- 不把作者 ABL/devinfo 作为新流程必需材料。

### 工作包 2：D1 生成与回滚（离线 fixture）

修改：

- `foundation/prep/edl.py`
- `foundation/prep/bridge.py`

测试：

- 锁定 devinfo → 生成 D1，只有 0x10/0x18 两字节变化；
- 已解锁 devinfo → 跳过；
- 错误魔数/长度/标志 → 中止；
- ABL 写入失败 → devinfo + 已尝试 ABL 都回滚；
- 回执记录 D1 原始/生成 hash；
- 自研 ABL 两槽：a/b 不同时写两槽；
- 空写自检、读回、失败恢复仍通过。

### 工作包 3：USB 状态机与启动分类（离线）

新增：

- `foundation/prep/usb_state.py`
- `tests/test_prep_usb_state.py`
- `workbench/web` 状态条

测试：

- 9008、900e、2ca3:0025、其他 USB、无 USB；
- ADB 就绪/fastboot 就绪；
- `ioreg` 文本/plist 两种输入；
- macOS 授权日志提示；
- 900e 不出现“可 EDL”按钮。

### 工作包 4：boot cmdline 与失败分类（离线 + 真机验收准备）

修改：

- `foundation/prep/boot.py`
- `foundation/prep/bridge.py`

测试：

- engineering/secure_debug 正确；
- production 或字段缺失 → 失败；
- root 但 cmdline 不对 → 明确失败；
- 无 USB/900e/无 ADB/非 root 分类；
- 120s 超时提示重插，不自动重写。

### 工作包 5：UI/API 完成与离线验收

- 路由选择
- 材料状态
- USB 状态
- D1 结果
- cmdline/root 结果显示
- 失败恢复提示
- 浏览器 fixture 测试

### 工作包 6：实验机真机验收（设备验收方）

前置：

- 实验机 0799FF23；
- 备份当前 root 状态；
- 恢复 stock ABL 两槽 + 锁定 devinfo；
- 正常启动，确认无 ADB；
- 9008 可用。

步骤：

1. Workbench 识别普通 USB；
2. 进入 9008；
3. Workbench 备份 GPT/devinfo/ABL；
4. 生成 D1；
5. 写自研 ABL 两槽；
6. 复位/开机；
7. `verify-boot`：
   - root；
   - engineering/secure_debug；
   - 四服务；
8. 回滚测试；
9. 再从 stock 重复一次。

通过判据：

- 冷启动 root；
- cmdline 正确；
- 回滚后 stock 正常；
- 回执含 D1/ABL/cmdline 证据。

### 工作包 7：第二台 A5 真机验收（需用户明确授权）

- 仅在同一固件 profile；
- 先只读备份；
- Workbench 生成 D1；
- 写候选 ABL 两槽；
- 冷启动验收；
- 失败回滚。

### 工作包 8：文档与发布边界

- `workbench/QUICKSTART.md`
- `foundation/prep/README.md`
- 明确：
  - 非官方 ABL；
  - XBL 签名未强制仅本机验证；
  - 同固件限制；
  - userdata 默认不写；
  - 恢复材料来源；
  - 900e/macOS 授权处理。

## 5. 代码实施方交付物

- 源码改动；
- 单元测试/fixture/浏览器测试；
- manifest 和 fixture 材料；
- `release/WORKBENCH_ROOT_FLOW_IMPLEMENTATION.md` 实施记录；
- 测试命令和结果；
- 明确未执行任何真机操作。

## 6. 设备验收方交付物

- 实验机/第二台操作回执；
- 冷启动 root/cmdline/服务证据；
- 回滚回执；
- 失败时保留现场和日志；
- 更新台账/CHANGELOG/报告。

## 7. 风险与限制

1. **ABL 签名**：候选 ABL 的 PH2 ECDSA 未重签；本机 XBL 未强制，不代表所有固件。
2. **D1 仅两字节**：目前实验机验证通过；跨设备仍需第二台复验。
3. **macOS USB 授权**：无法程序化点“允许”，Workbench 只能检测并提示。
4. **900e**：QDL/loader 中间态不能当正常相机；只能物理断电长按电源。
5. **loader**：必须使用已验证的 `b85f...`；错误 loader 会 configure timeout。
6. **不写 userdata**：本流程不涉及 userdata；不要加入默认路径。
7. **跨固件**：本计划只针对 `ac204-b4deabe-5.15.123-ab602`；其他固件需重新定位 ABL 补丁和验证。

## 8. 验收清单

- [ ] 新路线 manifest 固定 ABL `b5c0...`、loader `b85f...`
- [ ] 旧作者路线不被误用
- [ ] D1 从本机 devinfo 生成，只有两字节变化
- [ ] devinfo 失败回滚
- [ ] ABL 两槽写/读回/失败回滚
- [ ] boot 检查 root + 四服务 + cmdline
- [ ] USB 状态机识别 900e/DJI 普通 USB/9008/absent
- [ ] macOS 授权提示
- [ ] UI 显示路线/材料/USB/验证结果
- [ ] 离线测试全过
- [ ] 实验机 stock→root→回滚全流程通过
- [ ] 第二台 A5 复验通过
- [ ] 文档和风险边界更新

## 9. 当前建议

先做工作包 1–5（纯离线），不要触碰相机；离线测试通过后，再由设备验收会话做工作包 6。工作包 7 必须等实验机全流程通过后再进行。
