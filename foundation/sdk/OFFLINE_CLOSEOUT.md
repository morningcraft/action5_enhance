# SD4/SD5 离线收口合同（Codex implementation lane）

> 状态：待 Codex 实施。起点 `9cb1e2b`。Phase A 真机已由 DSH/操作者完成，实验机终态为 0.4 组合；本任务**不连接、不唤醒、不写入任何相机**。
> 目标：把不依赖真机的收口工作做成可复核的代码、测试和 test-only 候选，为 Phase B 真机验收准备材料。**不产出可公开发布候选，不声称 Phase B/目标 Linux 已通过。**

## 0. 已知事实与边界

- Phase A 已通过：四包 0.4→0.5.1、LUT/1x/2x/1:1/2.39:1/JPEG+RAW/1080p 录像、整组回滚、重启后 0.5.1 再回滚 0.4。回执在 `action5/notes/evidence/2026-11-22_target_test_phaseA/RESULT.md`（研究仓）。
- 实验机 `/data` 仅 94MB；Phase A 中一次 apply 因空间耗尽进入 pending，`recover` 得到 `discarded-preparation` 后重试成功。**这是本任务必须修的离线问题。**
- 现有已签 `1.1.0-rc.1`、`1.1.0-target.1` 不得改写或覆盖。新产物放新目录/新版本。
- `native-adapters.json` 生产默认始终 `enabled:false / offline-only`；Phase B 只能由独立 signed test policy 在受限会话中启用，普通候选/环境变量/CLI 参数不得绕过。
- GUI renderer 当前只到 JSON 模型桥；离线可做 Foundation 自有 renderer 边界和 fixture，不能伪造原厂页面已显示。
- Phase A 的实验机未被本任务使用；不得运行 ADB/EDL/prep/拍照/安装。

## 1. WP1：`/data` 空间守卫（优先）

### 目标

在 package plan/apply 写设备之前，用只读检查确认 `/data` 能容纳本次事务；不足时**在创建 `run-*` staging 前失败**，给出实际余量和可操作提示，不自动删除用户数据。

### 实现要求

- `workbench/device_host.py` 的只读目标信息增加 storage 字段，至少：
  - `data_total_bytes`、`data_free_bytes`、`data_free_inodes`
  - 用 `/data` 的 `statvfs` 读取；不可用/非 root/读取失败时 fail closed，不能默认为足够。
- 新增纯函数（建议 `workbench/storage_gate.py`）：
  - 输入：当前 free bytes/inodes、预计 staging bytes、当前是否 pending；
  - 输出：`ok`、`required_bytes`、`reason`；
  - 常量集中定义，至少最低保留 `16 MiB`；预计值取本次实际要 staging 的 support 文件 + 四包归档 + 余量，不硬编码某一版本包大小；
  - 同时检查 inode；阈值/公式必须有单元测试，不靠目测。
- `workbench/package_bridge.py` 的 `apply` 在创建设备 staging 前调用；`plan` 中只读展示 storage/要求（不能把“不足”当成可继续）。
- 失败信息需包含：当前 free、预计 required、`pending` 状态、建议“先执行 Workbench recover 或由操作者清理项目自有 staging”；**不要自动删除**。
- 允许增加一个**只读**诊断命令/接口（例如 state 中带 storage），但不要为本任务引入任意设备 shell 或自动清理。
- 仍保持 Phase A 的完整 cohort/回滚规则；空间守卫不能放宽其他限制。

### 测试

- 纯函数边界：15 MiB fail、16 MiB pass、inode 不足 fail、pending 优先报 pending；
- `DeviceHost.target_test_info` 的 storage 字段 mock/解析测试，不触发真实设备；
- 真实 apply 路径的 dry-run/mock：空间不足时在 `run-*` 创建前抛错；
- Phase A/target-test 回归不退化。

## 2. WP2：Phase B signed policy + preview adapter（离线）

### 目标

为下一轮真机 Phase B 准备一个**独立、可复核、默认关闭**的 test-only 模式；第一轮只允许 `preview-frame` 和 `example-preview-marker`，不开放 JPEG/GUI/工程/EDL。

### 策略

- 新增 Phase B test policy（文件名/模块可自定，但必须是独立文件 + 独立签名 + 独立 marker）：
  - `channel`/`phase` 不得与 Phase A 相同，例如 `local-target-test` + `B-adapter-acceptance`，或独立 channel；
  - `publishable:false`、`hardware_acceptance:not-performed`、`hardware_validated:false`；
  - `adapters` 只允许 `preview-frame`（第一轮）；不得允许 `jpeg-return`/`gui-page`/`device-command`/`photo-geometry` 同时打开；
  - 绑定根 release、Workbench policy、默认包 build marker；缺一/错签/普通候选复制配置均拒绝；
  - 默认启动仍是离线优先，adapters 默认 OFF；操作者确认后才进入 Phase B 测试。
- 修改 Foundation 启动/适配器策略读取时：
  - 生产路径仍拒绝非 `enabled:false/offline-only`；
  - Phase B policy 只在明确的 test candidate/session 下接受，且必须由已签名 policy 驱动；
  - 不能让普通 Workbench、环境变量或裸 CLI 打开 adapter。
- 增加负向测试：缺签、错 channel/phase、普通候选、打开多个 adapter、hardware true、publishable true、Phase A policy 冒充 Phase B、Phase B policy 用于正式候选，全部拒绝。

### GUI renderer 离线边界

- 在 `foundation/runtime/` 增加 Foundation 自有 renderer 边界，消费 `GuiPageBridge.snapshot()`，只产生基础类型/JSON display list；不接触原厂指针、回调、对象。
- 提供 fixture/fake renderer 测试 mount→update→unmount、revision/generation、旧事件拒绝、页面数量/控件上限、非法模型拒绝。
- **不得声称原厂 GUI 页面已显示**。实际 OEM renderer 挂载、前后屏位置/方向/刷新率仍属于 Phase B 真机验收；如果本地没有可验证的 OEM ABI，明确留为 target-gated，不要编造接口。

### 候选

- 构建新 test-only 候选 `1.1.0-target.2`（或经批准的新 target 版本）：
  - 不覆盖 `1.1.0-target.1`；
  - 支持 Phase A 四包迁移/回滚，另含 Phase B preview-only 策略；
  - `publishable:false`，不能作为正式发布候选；
  - 仍使用项目长期 Ed25519 身份签名；私钥只在仓外受限目录，不输出/不复制；
  - 含回滚链和 Phase A 回退基线。
- 候选构建后做源码重建、签名/负向检查；不得在本轮生成 `publishable:true` 的候选。

## 3. WP3：正式发布候选（本轮不做）

- 不在本任务构建 `publishable:true` / 正式 1.1.0 候选；等 Phase B 真机通过后由 Lead 统一批准。
- 但必须保留可复用的 target.2 构建参数、Phase B 文档和验收矩阵，方便后续转正式候选。
- Developer ID、公证、公开仓库/许可证审查不在本任务。

## 4. 文件归属与写范围

| 区域 | 主责 | 说明 |
| --- | --- | --- |
| `workbench/`, `foundation/runtime/`, `foundation/host/`, `tools/`, `tests/` | Codex | 本任务代码/测试 |
| `foundation/sdk/PHASE_B_OFFLINE.md`（新增实现说明） | Codex | 只写实现/限制，不改 Lead 的发布边界 |
| `release/PHASE_B_TEST_PLAN.md`、知识库、发布说明、最终回执复核 | DSH/Lead | Phase B 真机计划与发布收口 |
| 已签 `dist/sd4/*`、`dist/target-test/*` | 只读 | 不覆盖、不改写 |
| 设备 | 禁止 | 本任务不连相机 |

Codex 不要修改 `action5/` 研究仓的 Phase A 回执；DSH 不改 Codex 正在写的代码文件。若需要跨区域文档，先写清楚再合并。

## 5. 验收命令（本机、无相机）

```sh
cd action5_enhance
A5_ZIG=/path/to/zig python3 -B -m unittest discover -s tests
python3 -B -m unittest discover -s capabilities/a5CLI
python3 tools/verify-candidate.py dist/target-test/Action5-1.1.0-target.2 \
  --public-key release/keys/action5-release-ed25519-v1.pub.pem
node tests/workbench_native_browser.mjs
```

要求：

- 全仓测试通过（允许既有便携 runtime 条件跳过）；CLI 34 通过；
- Phase A/target-test 回归不退化；
- 新 target.2 32 件工件、递归内容、签名/回滚链、负向检查通过；
- 从 SourceZip 重建四包一致；
- 无私有密钥、私有 `/Users/` 路径、LUT 资源、个人媒体、固件资源；
- 结果写入研究仓 evidence（Codex 回执 + HANDOFF），注明“仅离线，Phase B 真机未验”。

## 6. 明确不做

- 连接/唤醒/写入实验机；ADB/EDL/prep/拍照/装包；
- 打开生产 adapters、把 Phase B policy 用于日常机；
- 自动删除用户数据或自动清理非项目 staging；
- 生成正式/可公开发布候选、改已签候选、改 rc.5/rc.6；
- Developer ID/公证、公开发布、Windows/便携机器验证；
- 把 fixture/GUI fake 结果写成真机页面、角标、预算或功耗通过。
