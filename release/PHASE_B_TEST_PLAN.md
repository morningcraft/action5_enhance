> **2026-11-29：Phase B/target.8 暂停**。compat 快照在 `spike/foundation-python-compat` @32cc52b；不合并/构建/上机。当前先做解锁/安装 Web 工作台。

# PHASE B TEST PLAN / NOT FOR PUBLICATION

> 2026-11-24 target.6候选更新：仅把USB重连提示与显式版本门带入新Workbench，四包及marker与target.5原字节相同；下方target.5 Phase A/影像、安装修复和重启A/B均保留为历史证据，不代表target.6或Phase B已上机。target.6仍test-only/default OFF/不发布，须DSH独立复核，真机另授权。

> **2026-11-24 目标运行时阻塞**：target.6 Phase A冒烟通过；Phase B目标Python缺`mmap`/`resource`/`fcntl`，session未启动；target.7 WIP未解决。见`PHASE_B_TARGET_RUNTIME_BLOCKER.md`。
>
> **2026-11-24 步骤1修复**：target.5 Workbench 重新解包后完成 0.5.3 安装→回滚0.4冒烟，committed c7e.../a41f...；相机终态0.4、无Phase B。target.5 已签不改；target.6 任务书见 `CODEX_TARGET6_TASK.md`。Phase B 真机仍需用户明确授权。

> 状态：**target.5 Phase A/影像已于 2026-11-24 执行并通过；A/B 重启对照显示 0.4 基线与 0.5.3 目标均在重启后 120s 内未自动枚举 USB/ADB，均需操作者重插并选“进充电”；非 0.5.3 独有**。Phase B 仍未授权/未执行。target.5 控制面离线复核已通过。这是 DSH/Lead 的测试计划，不是 Codex 的验收结果。target.5 Phase A 已完成 0.4→Foundation0.5.3 + 三包0.5.2→0.4；重启异常未归因。Phase B 仍须用户明确授权；执行前确认 USB 已枚举、相机已选“进充电”，会话期间不重启。相机重启后若工作台未连接，先重新插拔数据线并在相机 USB 菜单选择“仅充电/进充电”，不要据此判断系统未启动。
>
> 候选已更新为 `1.1.0-target.5`：Foundation 0.5.3，其余三包 0.5.2；控制器/P1/P2/原子锁已实现并完成 DSH 离线复核。target.5 仍 test-only；已签产物内嵌的旧计划文本不随本文件改动，操作者以本仓 `release/PHASE_B_TEST_PLAN.md` 为准；如需一致发行物，另建新版本，不改写 target.5。
> 目标：只验证 preview-frame + `sdk-example-preview-marker 0.1.0` 的受限会话、默认 OFF、失败回退和清理；不验证 OEM 页面、JPEG/GUI/command 或正式发布。

> 可信控制器实现合约：`foundation/sdk/PHASE_B_CONTROL_CONTRACT.md`。Codex 已实现、DSH 离线复核已通过；但 target.5 重启异常/目标兼容性未验，不开始 Phase B。

## 1. 前置条件

### 候选

- `dist/target-test/Action5-1.1.0-target.6`，Foundation 0.5.3 + a5CLI/photo-enhance/devtools-ui 0.5.2，`publishable:false`，`local-target-test`。
- 独立 B policy：`local-target-test-adapter` / `B-adapter-acceptance`，仅 `preview-frame`，default OFF，hardware false/not-performed。
- 用独立可信公钥验签；不信任候选自带的拷贝。
- 记录候选 root release/Source 冻结版本/全部工件 SHA。

### 操作者/设备

- 明确授权的是**实验机**，不是 stock/reference/首发机；本轮测试授权不能自动扩展到其它设备。
- 当前为 0.4 完整组合；Root ADB、相机空闲、双屏亮、无弹窗、电量/散热/充电正常。
- 备份当前四包、设置、LUT/用户目录、媒体索引；记录回滚锚点。
- `/data` 余量由 Workbench `storage_plan` 实际读取；**不能只看固定 16MiB**。空间不足时停止，不自动清理；由操作者只清项目自有 staging。
- pending/native 残留/adapters 已开启/危险状态任一出现即停。

### Phase B 控制面（当前缺口）

执行前必须存在一个**可信控制面**：

- 能生成 fresh operator confirmation（设备 ID、boot、policy SHA、nonce、有效期）；
- 能启动/停止 `PreviewTestSession`，并回传会话回执；
- 不能在目标上用裸 CLI、环境变量、手写 hint、改 `native-adapters.json` 绕过；
- 控制面本身须由 DSH/Codex 审核，不能由测试操作者临时手写脚本冒充。

**Phase B 仍须用户明确授权；执行前确认 USB 已枚举、相机已选“进充电”，会话期间不重启。相机重启后若工作台未连接，先重新插拔数据线并在相机 USB 菜单选择“仅充电/进充电”，不要据此判断系统未启动。** `Start-Camera.command` 只进入 Phase A；`Start-PhaseB.command` 进入已实现的控制面，但本轮未授权目标执行。

## 2. Phase A 门（先过 target.5 / Foundation 0.5.3，不继承旧结论）

### A1：容量检查

1. 连接实验机后只读读取 `/data` total/free/inodes、pending、native 状态。
2. 让 Workbench 生成 0.4→target.5 cohort 的 plan，记录实际 `required_bytes/required_inodes` 与当前 free。
3. 不足则停止，不自动清用户媒体/LUT/设置；必要时操作者清理项目自有 staging 后再重试。
4. 计划必须显示四包完整 cohort；不得局部安装。

### A2：target.5 迁移

1. 应用四包 0.4→Foundation0.5.3 + 三包0.5.2；记录 committed receipt。
2. 校验四包版本、Foundation health、`dji_camera3/qmmf-server/gui/sub_gui` active、无 pending。
3. 双屏截图/布局；LUT 保持；普通照片、LUT、1x/2x、裁切、JPEG+RAW、录像按既有 Phase A 判据。
4. 任何异常即停，不重复未知是否提交的事务。

### A3：回滚

1. 整组回滚到 0.4.2/0.4.0/0.4.1/0.4.0。
2. 校验版本/健康/双屏/LUT/设置/媒体索引；原有媒体不改。
3. 记录 target.5/Foundation0.5.3 不继承 0.5.2 的结论。

只有 A1–A3 全绿，才进入 Phase B。

## 3. Phase B 测试矩阵

### B1：默认 OFF

- 在**未启动 test session** 时：
  - `/data/local/a5-2x/foundation/native-adapters.json` 仍为 `enabled:false / offline-only`；
  - 无 preview session hint/socket/worker；
  - 普通照片/录像路径与 0.5.2 Phase A 一致；
  - 任何 attempt 用裸 CLI/环境变量/改文件启动 preview 都被拒绝。
- 记录只读状态/截图；不安装 marker。

### B2：签名会话

使用可信控制面：

1. 生成 fresh operator confirmation（同一设备/boot/policy SHA/nonce）；
2. 启动 `PreviewTestSession`；记录 receipt、policy SHA、boot、expires_at（≤300s）；
3. 校验：只有精确 SHA 的 marker + preview-frame 被接受；其它 slot 拒绝；
4. 校验：会话不写 regular native ledger；不改 production `native-adapters.json`；
5. 校验：会话活动期间四包迁移/回滚被阻止；维护锁互斥。

### B3：preview marker

- `example-preview-marker` 只在**自有 RGBA display copy** 左上角画 2×2 cyan；不改原厂 buffer/原厂输入。
- 前后屏分别记录：预期位置/方向/可见性；由于输出是 display copy，不能用“原厂页面已显示”表述。
- 检查原厂预览、GUI、普通拍照/录像返回是否正常；检查其他像素/源数据保持（按现有离线判据 + 截图/文件证据）。
- 记录任何双屏方向/刷新/位置异常；不在本版声明双屏通过，直到实屏确认。

### B4：关闭/超时/清理

- 主动关闭会话：hint/socket/worker 清除；四包锁释放；普通维护恢复。
- 300 秒自然到期：同样清理；不残留 worker/ledger。
- 会话关闭后再次普通预览/拍照/录像；production adapters 仍 OFF。
- 失败注入只在 fixture/离线做；目标上不故意破坏 root/服务。

### B5：卸载/恢复

- 关闭 session 后卸载 preview marker；确认 `/run` 无残留、native ledger 空、普通功能保持。
- 再次启动普通 Phase A 计划/回滚，验证无 preview 残留阻挡。
- 不测试 OEM 页面挂载；renderer 仅 Foundation JSON display list。

## 4. 停止/回滚规则

立即停止并回到 0.4：

- pending/unknown transaction；
- adapter policy 非 false；
- 签名/policy/boot/operator 任一不符；
- 会话超过期限或 hint/socket 历史状态异常；
- 相机服务重启/掉 ADB/双屏异常/拍照或录像异常；
- 空间不足；
- 任何把 preview result 写成 OEM/真机页面/8ms/功耗通过的迹象。

不重复未知提交状态；先读 receipt/pending，再 `recover`，再决定是否回滚。

## 5. 证据要求

- 候选验签报告、Source 冻结、package hashes；
- Phase A 0.5.2 migration/rollback receipts；
- `/data` free/required/inodes 记录；
- B session operator/receipt/policy SHA/boot/nonce/expiry；
- marker 前后截图（前后屏）、原厂预览/拍照/录像状态；
- session close/timeout 后的 hint/socket/worker/ledger 只读证据；
- production `native-adapters.json` 始终 false 的证据；
- 最终 0.4 状态、LUT/设置/媒体保持。

## 6. 明确不做/不宣称

- 不把 target.5 当正式候选；
- 不启用 JPEG/GUI/command/geometry；
- 不把 Foundation display list 当 OEM 页面；
- 不做 8ms/功耗/热/充电结论；
- 不生成 publishable/正式 1.1.0；
- 不连接 stock/reference；不 EDL；不改系统分区。

## 7. 结论用语

通过时最多写：

> “target.5 Phase A/目标和 preview-only marker 在授权实验机上通过了本轮定义范围。”

不能写：

- “Phase B 全部通过”
- “OEM 页面已接入”
- “8ms/功耗已通过”
- “target.5 继承 0.5.2 结论”
- “可公开发布”
