# OFFLINE_CLOSEOUT 小修清单（Codex lane）

> 状态：待 Codex。对象是 `efb0cf6` 源码和已签 `1.1.0-target.2` 之后的**下一版**；不要改写、重签或覆盖已签 target.2。
> 本轮不连接相机；不重新打开 target.2 SourceZip，不把 target.2 当固定发布物。
> 如这些修改导致代码变化，统一生成新的 test-only `target.3` / 新 Source 冻结；target.2 保留原字节作为对照。

## F1：清理 `target_gate.py` 的 0.5.1 常量

### 现状

`workbench/target_gate.py` 仍有：

```python
CONFIRMATION = 'TEST-0.5.1-OFF'
COHORT = { ... '0.5.1' ... }
```

当前 target.2 路径实际通过 policy `cohort` 动态计算确认词和计划 cohort，功能没有被这个常量直接打断；但：

- 任何遗漏传 `cohort` 的调用会回落到 0.5.1；
- 测试 `test_target_launch.py` 只覆盖 target.1，没有 target.2 的确认/回执/计划测试；
- 错误文案和注释仍写 0.5.1，容易让下一轮或外部操作者误用。

### 修改要求

1. 明确区分：
   - `TARGET1_COHORT`（仅 target.1 旧测试用）；
   - `cohort_for(policy)`（唯一正式路径）；
   - `confirmation_for(cohort)`，确认词由 cohort 派生，不再有默认 0.5.1 的全局可选值。
2. `validate_receipt`、`target_test.py`、`phase_a_request`、错误文案、注释全部使用传入 cohort；不保留“缺省就是 0.5.1”的隐式行为。
3. 修正“Phase A plan must produce exact new 0.5.1 ...”等过期文案。
4. **不改变** target.1 旧语义；target.1 仍是 0.5.1，target.2+ 使用 0.5.2。

### 测试

新增/修改：

- target.2 的 `operator_flow` 使用 `TEST-0.5.2-OFF`；错误确认词无设备读取；
- target.2 `validate_receipt` 接受派生确认、拒绝 0.5.1 确认；
- target.2 fixture plan 的 install 期望 exact 0.5.2，rollback 期望 M6 0.4 组合；
- target.1 既有测试保持通过。

验收：`python3 -B -m unittest discover -s tests` 全绿（条件跳过可保留），CLI 34。

## F2：容量守卫文档/门限表述对齐

### 现状

`storage_gate.evaluate_storage({...}, 0, False) == ok` 的单元边界是 16MiB；但实际 `estimate_transaction` 还包含：

- 2MiB `DURABLE_WRITE_MARGIN_BYTES`；
- support/request；
- journal before/after；
- 临时恢复写入；
- archive/unpacked 文件。

因此实际 apply 的最低需求 >16MiB。回执/`PHASE_B_OFFLINE.md` 的“最低保留16MiB”容易被误读成“16MiB 一定能 apply”。

### 修改要求

1. 在 `PHASE_B_OFFLINE.md`、回执或测试名中明确：
   - “最低保留 16MiB”是硬下限；
   - 实际 required = 16MiB + 事务估算（含 2MiB margin 和 journal/unpacked）；
   - 目标验收必须使用 `storage_plan` 的实际 `required_bytes`，不能只看固定值。
2. 增加一个非空 staging 的测试：用一份真实小型 support/request/archive 估算，断言 required 与 `evaluate_storage` 一致，并覆盖“free 恰好低于 required 时失败”。
3. 不改变 fail-closed、不自动清理、pending 优先恢复的语义。

## F3：明确 Phase B 目标控制面缺口

这不是一个小 patch，但必须在本轮记录中显式登记：

- target.2 的 `Start-Camera.command` 仍进入 **Phase A**；
- `PreviewTestSession` 只是 Foundation 侧 API，候选没有 target 侧的操作者入口/控制器来生成签名 approval、启停 300 秒会话、回传收据；
- 因此在控制面和 `PHASE_B_TEST_PLAN.md` 完成前，**不得**用以下方式尝试 Phase B：
  - 手写 preview hint；
  - 改 `native-adapters.json`；
  - 裸 CLI/环境变量；
  - 直接把 target.2 当正式 Phase B 候选。

要求：

1. 在候选 UI/START 文案或 `PHASE_B_OFFLINE.md` 明确“B policy 存在但目标 B 入口未实现”；
2. 下一阶段另立 Phase B 控制面合同，不要在本小修里仓促塞入目标控制器；
3. 若测试需要 B 接口，只允许 fixture/模拟，不把模拟当目标证据。

## F4：交付边界

- 本清单只允许改源码/测试/文档，不生成正式候选；
- 若修改代码，生成新的 `target.3`/Source 冻结，旧 target.2 原字节不变；
- 私钥仍在仓外，不复制/不输出；
- 不连接/不唤醒相机，不运行 ADB/EDL/prep；
- 完成后交 DSH 独立复核，再决定是否进入 Phase A target.2/target.3 真机。

## 验收命令

```sh
cd action5_enhance
A5_ZIG=/path/to/zig python3 -B -m unittest discover -s tests
python3 -B -m unittest discover -s capabilities/a5CLI
python3 tools/check-knowledge.py
```

如果生成新候选，再跑 `verify-candidate.py` 和 SourceZip 复建；本轮不要求生成正式候选。
