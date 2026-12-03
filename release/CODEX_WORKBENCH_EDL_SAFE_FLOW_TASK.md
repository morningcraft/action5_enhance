# Codex 任务：Workbench EDL 安全流程与恢复模拟

- 日期：2026-11-29
- 目标仓库：`/Users/raven/dev/action5_enhance`
- 当前基线分支：`feat/public-workbench`（最新 `79903b6`；本任务从该线新建分支）
- 证据来源：`/Users/raven/dev/action_reverse/action5/notes/evidence/2026-11-29_public_workbench_real/`
- 执行者：**Codex 实现**；DSH 复核与真机验收
- 决策：推荐 Codex；涉及 Python prep 后端、Node 本地服务、浏览器状态机、Playwright 与失败恢复，属于跨栈产品化改动，不适合在 DSH 研究轮里顺手改
- 设备边界：Codex 不连接真实相机、不执行 EDL/解锁/恢复；真机由 DSH 执行

## 1. 背景与根因（已真机确认）

2026-11-29 在实验机 `0799FF23` 上执行了一次真实 EDL：

- 9008 → Sahara/Firehose 成功
- 备份 devinfo/ABL/userdata、两遍比较、自检通过
- 写入 devinfo、ABL（ABL 已是同哈希工程版，unchanged）、工程 userdata
- 回执：`action5/notes/evidence/2026-11-29_public_workbench_real/edl-unlock-success.json`

重启后相机停在 DJI logo，但 ADB/root 仍可用。原因：

1. 工程 `userdata` 覆盖了 `/data/local/a5-2x`，扩展载荷消失
2. 根分区仍保留上一版 Foundation 的：
   - `gui.service.d/91-a5-foundation.conf`
   - `qmmf-server.service.d/91-a5-foundation.conf`
   - `sub_gui.service.d/91-a5-foundation.conf`
   - `dji_camera3.service.d/91-a5-foundation.conf`
3. 这些 drop-in 把服务启动指向 `/data/local/a5-2x/foundation/launch.sh`
4. launch.sh 已不存在 → `gui/qmmf/sub_gui/dji_camera3/a5-foundation` 失败 → 卡 logo
5. 手工禁用 drop-in 后原厂服务恢复；随后重装四包，并更新 photo-enhance 0.4.2

**结论：修复点在 Workbench 的 EDL 生命周期，不在 enhance 包。** 包进程在 GUI 起不来时没有机会运行。

## 2. 必须实现的行为

### 2.1 EDL unlock 默认不写工程 userdata

根来自 `devinfo + 工程 ABL`；工程 userdata 是作者机器的 `/data` 数据，不是 root 必需项，且是本次卡 logo 的直接原因。

要求：

- `foundation/prep/edl.py:run_unlock()` 增加 `include_userdata` 参数（默认 `False`）
- `foundation/prep/bridge.py:command_unlock()` 增加 `include_userdata`
- CLI：`bridge.py unlock` 增加 `--skip-userdata` / `--include-userdata`；默认行为必须是 **skip**
- `--include-userdata` 才执行：userdata 备份、自检、写入、回执字段
- skip 时回执明确记录：`userdata: {"written": false, "reason": "default-safe"}`，不得假装已写
- `run_unlock` 仍必须备份/写入 devinfo、ABL；ABL unchanged 仍要校验并记录

### 2.2 materials 的 userdata 变为可选

当前 `foundation/prep/images.py` 四件材料全必须。修改：

- `abl-factory.img`、`prog_ufs_firehose_sm8550.elf` 仍必须（用户自备）
- `devinfo` 目标机原值由 EDL 会话读取/备份；`devinfo_unlocked.bin` 仅作为可选的用户覆盖材料
- `userdata.img` 在默认 skip 下可以为缺省；只有 `include_userdata=True` 时校验
- `status` 返回 `materials.ready` 时区分 `ready_for_default` / `ready_for_full`
- 不得降低 ABL/loader/可选 devinfo 覆盖材料的 SHA 校验
- 自生成 devinfo 的实现以 2.6 + DSH 合同为准；未获合同时保留“必须使用用户提供的 devinfo 覆盖材料”的 fallback

### 2.3 已装扩展的相机必须保护 `/data`

在普通 USB 模式下，Workbench 能读到：

- `/data/local/a5-2x/active-packages.json`
- `/data/local/a5-2x`
- `/usr/lib/systemd/system/*/91-a5-foundation.conf`

要求：

- 在 `prepare` 状态中增加 `extensions_installed`（或等价字段）和 `data_guard` 提示
- 若检测到扩展已安装：
  - 强制/默认 skip userdata
  - UI 明确显示“保留当前 /data 与扩展配置”
  - 不允许用户无意中打开 include-userdata；必须二次确认
- 若用户确实要写 userdata，先记录哪些 drop-in 存在，写入后必须进入恢复/清理路径（见 2.4）

### 2.4 EDL 后必须验证启动，不得直接报成功

EDL 写入不是成功终点。Workbench 必须在 reset 后：

1. 轮询普通 USB ADB，最长 120s
2. 若 ADB 回来：
   - `adb shell id` 检查 root
   - 检查 `gui.service`、`sub_gui.service`、`qmmf-server.service`、`dji_camera3.service`
   - 检查 `/data/local/a5-2x/foundation/launch.sh`
   - 若扩展缺失但 drop-in 存在，提供 **修复原厂启动** 操作或自动执行：
     - remount rw
     - 备份并禁用 4 个 `91-a5-foundation.conf` 与 `a5-foundation.service` / `a5-photo-watch.service`
     - daemon-reload
     - 启动原厂 servicemanager/init_display/leprop/dji_camera3/qmmf-server/gui/sub_gui
     - remount ro
   - 修复后重新检查并展示结果
3. 若 ADB 未回来：
   - 不显示“完成”
   - 进入“需现场重插/唤醒”状态，展示回执 session 路径
   - 允许用户重新检测；不得自动重复写入

注意：修复动作只能在 ADB root 可用时做；9008 阶段没有 ADB。

### 2.5 浏览器 EDL 恢复/回滚模拟

Workbench 已有：

- `GET /api/prepare`
- `POST /api/prepare/identify`
- `POST /api/prepare/unlock`
- `POST /api/prepare/restore`
- `POST /api/prepare/reset`
- 页面按钮 `#prepare-restore`

需要补齐并验证：

- `restore` 的 plan/confirm 两步在浏览器中真实可走：
  - 先生成 plan，不写
  - 展示 session、将写分区、ABL/devinfo/userdata 哈希
  - 二次确认后写入
- 增加 `skip_userdata` UI 选项，与 unlock 语义一致
- 明确区分：
  - **会话回滚**：恢复到本次 preparation session 备份
  - **原厂恢复**：使用目标机原始 `abl_a_bkp` / `abl_b_bkp` / 原厂 devinfo / userdata（本次会话备份的 ABL 可能已是工程版，不能当原厂）
- 增加 **模拟/离线会话** 供浏览器验收：
  - 使用现有 `tests/test_prep_session.py` 的虚拟 Firehose 或等价 fake，生成 session/receipt
  - 不需要真实设备即可点击 unlock → reset → restore plan → restore yes
  - 模拟成功和失败两条路径
- Playwright 验收：
  - fixture/离线模式可打开 prepare 面板
  - unlock 前显示材料/guard 状态
  - plan 预览出现，不写盘
  - 模拟 reset 后进入 boot verification
  - restore plan/confirm 两步可见
  - 失败时显示现场处理提示，不显示成功

#### 2.6 devinfo 自生成（与 DSH 逆向结论衔接）

`abl-factory.img` 仍是用户自备第三方材料；但 `devinfo` 不应再要求用户提供作者文件。

要求（与 `action5/notes/action5_2026_11_29_工程镜像逆向与复刻判定.md` 配合）：

- EDL 会话先读取并备份目标机自己的 devinfo（两遍比较）
- 校验 13 字节魔数 `ANDROID-BOOT!`
- 在目标机副本上置解锁字段（具体 offset/保留字段由 DSH 的 devinfo 合同给出）
- 保留目标机原有 64B 高熵/设备字段，不复制作者机器的值
- 回读校验并记录前后哈希
- 允许 `devinfo_unlocked.bin` 作为用户覆盖材料，但默认优先自生成
- 未在锁定设备验证前，不得把自生成 devinfo 标为“已验证”

## 2.7 回执与状态

- 回执增加：
  - `userdata_skipped`
  - `extensions_installed`
  - `boot_verification`（`pending`/`ok`/`needs_replug`/`repaired`/`failed`）
  - `repair`（做了什么、前后 PID/服务状态）
- 状态机不能把“写入成功”等同于“启动成功”
- 页面摘要必须显示 boot verification 结果

## 3. 测试要求

### 单元/集成

- `tests/test_prep_edl.py`：
  - 默认 unlock 不写 userdata；devinfo/ABL 照常
  - include-userdata 才写 userdata
  - 缺 userdata 材料时默认路径仍可 ready；full 路径拒绝
- `tests/test_prep_bridge.py`：
  - CLI 默认 skip；`--include-userdata` 切换
  - 缺 userdata 的 materials 状态
  - 异常时不把状态标成功
- `tests/test_prep_restore.py`：
  - session 回滚与原厂恢复分开
  - skip userdata 生效
- `tests/test_workbench_bridge.py` / `tests/workbench_browser.mjs`：
  - unlock 默认 guard
  - restore plan 预览
  - boot verification / repair 状态
  - 浏览器模拟流程
- 新增一个 **fixture EDL browser test**：不连接真实相机，使用虚拟 9008/Firehose 或 mock prep bridge

### 真机验收（DSH）

- 普通 USB → 9008 → Workbench 页面 unlock（默认 skip userdata）→ 自动/手动启动
- 相机不再卡 logo
- ADB root、原厂服务、四包状态可读
- 再跑一次会话 restore plan（不确认写）与确认写（仅在有备份时）——由 DSH 决定是否真实执行
- 记录回执、服务 PID、启动结果

## 4. 明确不做

- 不内置酷安作者的 ABL、userdata、loader
- 不把第三方二进制打进公开包
- 不自动刷 system/boot/super/GPT
- 不在 Codex 环境连接相机
- 不修改 photo-enhance LUT 行为（已由 0.4.2 单独修复）

## 5. 交付物

- 代码与测试提交（新分支，建议 `fix/workbench-edl-safe-flow`）
- 更新 `workbench/README.md` / `SUPPORT_MATRIX.md` 的 EDL 安全说明
- 一份实施说明：改了什么、测试命令、浏览器验收截图/结构
- 不要求 Codex 生成 release ZIP；DSH 复核后决定

## 6. 验收命令

```bash
cd /Users/raven/dev/action5_enhance
python3 -m unittest tests.test_prep_edl tests.test_prep_bridge tests.test_prep_restore tests.test_prep_images
node tests/workbench_browser.mjs
# 以及任务新增的 fixture EDL browser test
```

## 7. 关键证据路径

- `action5/notes/evidence/2026-11-29_public_workbench_real/EDL_SUCCESS_2026-11-29.md`
- `.../REPAIR_2026-11-29.md`
- `.../edl-unlock-success.json`
- `.../boot-failure-diagnosis.txt`
