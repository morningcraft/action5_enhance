# CODEX TASK · target.6 test-only 候选（仅 Workbench USB 提示）

> 状态：**ready for Codex**  
> 基线源码：`19015bd`，Git clean  
> 角色：Codex 负责代码/构建/签名；DSH 独立复核，不代签、不改已签 target.5  
> 设备：不连接相机、不安装、不重启；target.6 仅 test-only 候选

## 1. 背景

- target.5 已签候选（`1.1.0-target.5`，Foundation0.5.3 + 三包0.5.2）保持原字节封存。
- target.5 Phase A/影像、重启 A/B、控制面离线复核已完成；Phase B 真机未授权/未执行。
- 源码 `19015bd` 已加入 Workbench USB 重启提示（页面 + QUICKSTART + 测试）。target.5 内没有这段 UI。
- 现在需要生成 **target.6 test-only 候选**，把该提示带入已签 Workbench；**不改四包载荷、不改控制器行为、不改 target.5**。

## 2. 目标版本与边界

- 版本：`1.1.0-target.6`
- cohort：`foundation 0.5.3` + `a5CLI/photo-enhance/devtools-ui 0.5.2`（与 target.5 完全同字节）
- `publishable:false`，`hardware_validated:false`，`adapters:disabled`，Phase B policy 默认 `off`
- 不启用 native、不安装 regular native、不做 EDL、不连接相机
- 不把 target.6 当正式候选；target.5 不得改写或覆盖

## 3. 必须实现的改动

### 3.1 版本门/构建器

1. `tools/candidate_policy.py`
   - 把 `1.1.0-target.6` 加入 Phase B preview policy 允许的版本。
   - `_cohort` / `make_target_config` 对 target.6 产生与 target.5 相同的 cohort（Foundation0.5.3，其余0.5.2）。
   - 文档字符串/错误文本同步 target.6。
2. `tools/build-candidate.py`
   - `--phase-b-preview` 的目标版本列表加入 `1.1.0-target.6`。
   - 把 `PHASE_B_HOST` 的包含条件从仅 `1.1.0-target.5` 扩展为 target.5/target.6（建议集合判断，避免下个版本再改）。
   - 保证 target.6 仍使用 `release/native-sdk-baseline-0.5.3.json` 和 target-test phase A 配置。
3. 显式 target 版本列表
   - `tests/test_phase_b_candidate.py`、`tests/test_target_launch.py`、`tests/test_preview_session.py` 以及其它显式断言 target.5 的地方，加入 target.6 或做参数化。
   - **不得放宽**验证：target.6 必须仍要求精确 cohort、Phase B policy、签名和 banner。
4. 文档/计划
   - 更新 `release/TARGET_TEST_PLAN.md`（如果引用 target.5）到 target.6，保留“test-only/不发布”边界。
   - 更新 `release/PHASE_B_CONTROL_TEST_PLAN.md`/`release/PHASE_B_TEST_PLAN.md` 中 target.5 候选路径为 target.6，但**不删除 target.5 的历史 Phase A/复核结论**。
   - 保留 `release/QUICKSTART.md` 与 `workbench/QUICKSTART.md` 的 USB 提示。

### 3.2 Workbench UI（源码已在基线）

必须原样进入 target.6 Workbench：

- `workbench/web/index.html` 中的 `id="usb-reconnect-note"` 常驻提示
- 文案要点：相机重启后若主机看不到设备，重新插拔 USB 数据线，在相机 USB 菜单选“仅充电/进充电”，再刷新；不要据此判断系统未启动
- `workbench/web/style.css` 的 `.usb-reconnect-note`
- `tests/test_workbench_web.py` 静态检查

## 4. 构建命令（建议）

从仓库根目录、干净源码：

```sh
python3 tools/build-candidate.py   --packages dist/target-test/Action5-1.1.0-target.5   --output dist/target-test/Action5-1.1.0-target.6   --version 1.1.0-target.6   --target-test   --baseline release/native-sdk-baseline-0.5.3.json   --phase-b-preview   --native-package dist/target-test/Action5-1.1.0-target.5/sdk-example-preview-marker-0.1.0.tar.gz   --native-signature dist/target-test/Action5-1.1.0-target.5/sdk-example-preview-marker-0.1.0.tar.gz.sig   --signing-private-key /Users/raven/.config/action5-enhance/signing/release-ed25519-v1/release-private.pem   --signing-public-key release/keys/action5-release-ed25519-v1.pub.pem   --signing-identity release/keys/action5-release-ed25519-v1.json
```

如果构建器要求单独的 Phase B preview marker archive，使用 target.5 构建时同一份已签 `sdk-example-preview-marker 0.1.0` 输入；不得替换/重签 marker 内容。

> 建议不要复用旧 `dist/target-test/Action5-1.1.0-target.5` 作为输出；输出必须是新目录。

## 5. 验收（Codex 必须全部留下回执）

### 5.1 静态/测试

- `git diff --check` 通过
- 主测试：405 发现 / 391 通过 / 14 条件跳过（允许新增测试导致数字上调，但必须全通过）
- `capabilities/a5CLI`：34 通过
- 知识库：24 页 / 185 链接
- `tests/test_workbench_web.py` 通过
- target.6 专属版本/cohort/Phase B policy 测试通过；不得把 target.5 测试改成永远通过

### 5.2 候选

- `python3 tools/verify-candidate.py dist/target-test/Action5-1.1.0-target.6 --public-key release/keys/action5-release-ed25519-v1.pub.pem`
  - 预期同 target.5 的 32 件 / 784 递归项 / 13 ELF，签名 verified；如果因 version 文本导致差异，解释清楚
- 候选 negative cases 数量不减少；至少覆盖错 key、改字节、错 cohort、缺失 Phase B policy、错 version
- 检查 target.6 Workbench ZIP：
  - `web/index.html` 含 `usb-reconnect-note`
  - 含“重新插拔 USB 数据线”和“仅充电/进充电”
  - 含 `TARGET TEST / NOT FOR PUBLICATION`
  - `Start-PhaseB.command` 存在且非 TTY 拒绝
- target.5 目录哈希与改动前一致（至少 `git status`/目录 digest 记录）

### 5.3 不做

- 不连接/不重启相机
- 不安装 target.6
- 不发布/不签名 Developer ID/不公证
- 不修改 target.5 已签产物
- 不加入 LUT 资源

## 6. 交付物

- `dist/target-test/Action5-1.1.0-target.6/`
  - `release.json` / `release.json.sig`
  - `Action5-Workbench-1.1.0-target.6-macOS.zip`
  - `Optional-capabilities-1.1.0-target.6.zip`
  - rollback/source ZIP 及签名
- 回执：`/Users/raven/dev/action_reverse/action5/notes/evidence/2026-11-24_target6_candidate/RESULT.md`
- 交接：同目录 `HANDOFF.md`
- 回执必须含：源码 revision、四包 SHA、Workbench ZIP SHA、release.json SHA、所有验证命令/结果、target.5 未改证明、未连接相机声明

## 7. DSH 复核边界

Codex 完成并提交回执后，DSH 再独立：
- 验 target.5 未被修改
- 重跑 target.6 验签/UI 静态检查/主测试
- 检查 target.6 版本 gate 没有放宽
- 决定是否进入 Phase B 真机；**本任务不授权 Phase B**。
