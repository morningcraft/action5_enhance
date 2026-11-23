# PHASE B TRUSTED CONTROLLER CONTRACT / NOT FOR PUBLICATION

> 状态：**待实现**。对象是 target.3 之后的 test-only 版本；target.3 已签字节不改。
> 角色：**Codex 实现；DSH 出合约与独立复核；用户另授权真机 Phase B**。
> 本轮不做目标真机 Phase B；先交付可离线验收的 host controller + target helper + 测试。

## 1. 目标

在已经存在的 `PreviewTestSession` / signed B policy 之上，补一个**可信、可审计、不会绕过生产 adapter 策略**的 Phase B 测试控制器：

- 操作者显式确认实验机、preview-only、≤300 秒；
- host 侧验证独立公钥与候选签名；
- target helper 用 Foundation 内置 pinned key 再验证 root/policy/build/marker；
- 启动、查询、停止 preview 会话；
- 自动清理 hint/socket/worker；
- 失败时不残留 adapter、不改生产 `native-adapters.json`、不写 regular native ledger；
- 全程没有裸 CLI/hint/环境变量绕过入口。

唯一允许的 adapter：`preview-frame`。唯一允许的 marker：`sdk-example-preview-marker 0.1.0`，SHA 必须等于 B policy 的 `package.archive_sha256`。

## 2. 现有基线与输入

- Foundation 0.5.2，`foundation/runtime/preview_session.py` 已有：
  - `validate_policy` / `verify_authority` / `approve`；
  - `PreviewTestSession.start/close`；
  - 300 秒上限、boot/operator 绑定、preview worker、hint、socket、清理。
- target.3 候选已签：
  - `workbench/phase-b-preview.json` + `.sig`；
  - `release.json` + `.sig`；
  - `dist/workbench-acceptance/build.json` + `.sig`；
  - `sdk-example-preview-marker-0.1.0.tar.gz` + `.sig`；
  - `release-public.pem` 是候选内公钥，**只能作为对照，不能作为独立信任源**。
- 当前没有 target 侧操作者入口；`Start-Camera` 仍只进 Phase A。
- 当前 0.5.2 Phase A 与重启已通过，但 Phase B 未运行。

## 3. 不可违反的安全不变量

1. **双端验签**：host 用独立可信公钥验签；target helper 再调用 `approve()`，使用 Foundation 内置 pinned key。任何一端失败都停止。
2. **operator 确认必须新鲜**：必须由当前操作者交互输入确认词；不得从文件、环境变量、默认值或命令行参数自动取得。
3. **禁止绕过**：不允许 `--force`、`--yes`、`--skip-*`、`--hint`、`--adapter`、`--env` 等入口；不允许手写 `/run/a5-2x/sdk/preview-session.enabled`；不允许直接改 `native-adapters.json`。
4. **生产策略静止**：启动前后 `native-adapters.json` 必须保持 `enabled:false / offline-only`；preview 会话不得写 regular native registry。
5. **根路径固定**：target helper 只从固定 root-owned staging 目录读取固定文件名；不接受任意用户路径、任意 shell、任意 stdin 命令。
6. **时限与失败关闭**：`duration` 必须在 10..300 秒；超过 300 拒绝；超时/EOF/SIGTERM/异常都走 `close()`；不重试未知状态，不自动清理用户数据。
7. **证据不泄露私钥**：host 不读取、不复制、不记录项目私钥；日志不含 token/私钥/完整环境。
8. **版本封闭**：只接受目标候选 `version`、B policy `version`、root `workbench`、build marker 一致；cohort 必须为 `0.5.2` 四包。
9. **候选不改写**：target.3 已签；本合约代码变更必须进新的 `target.4` test-only 候选，不重签/覆盖 target.3。

## 4. 交付物

Codex 需要新增/修改：

| 文件 | 作用 |
|---|---|
| `workbench/phase_b_controller.py` | host 侧 CLI/状态机：验证候选、读设备、交互确认、staging、启动 helper、监控、停止、清理、收据 |
| `workbench/phase_b_target.py` | target 侧固定 helper：`approve()`、`PreviewTestSession`、stdin 命令白名单、START/STATUS/END 输出 |
| `tests/test_phase_b_controller.py` | host 状态机/fixture/negative 测试 |
| `tests/test_phase_b_target.py` | target helper 参数、stdin、cleanup、失败路径测试（fixture，不连相机） |
| `release/PHASE_B_CONTROL_TEST_PLAN.md` | 如何离线验收、如何再申请真机 |
| `Start-PhaseB.command` 或 Workbench 入口 | 明确只进入 controller，不进入 Phase A；无参数绕过 |

候选打包时上述 host/helper/文档进入 Workbench/Source allowlist；如代码变化，重建 `1.1.0-target.4` test-only 并重新签名，target.3 保留。

## 5. Host controller 流程

建议命令：

```sh
python3 workbench/phase_b_controller.py --candidate <candidate-dir> --trusted-key <independent-public-key.pem>
```

禁止 `--yes/--force/--duration` 自动模式；duration 在交互中输入。

### 5.1 只读预检（不得写设备）

1. 解析 candidate；用**独立公钥**验 `release.json`、`phase-b-preview.json`、`build.json`、marker `.sig`。
2. 检查：
   - root `channel=local-target-test`、`publishable:false`、`target_adapters=disabled`；
   - `phase_b_policy` / `phase-b-preview.json` 完全一致；
   - policy cohort 四包 0.5.2；marker id/version/SHA 匹配；
   - release `workbench`/policy `version`/build marker 一致；
   - 候选内公钥与独立公钥 SPKI 一致（仅对照，不赋权）。
3. 通过 `DeviceHost`/ADB 只读读取：
   - camera ID、boot_id、profile、架构；
   - active-packages 四包 0.5.2；
   - `foundation-status.json` ready；
   - `native-adapters.json` 不存在或精确 `enabled:false/offline-only`；
   - regular native registry 空；`pending=false`；`native_service_present=false`；
   - `preview-session.enabled`、preview socket、preview worker 均不存在；
   - `/data` 和 `/run` 余量/事务需求；不足即停，不自动清用户数据。
4. 检查失败时只输出原因；不启动任何阶段。

### 5.2 操作者确认

交互依次要求：

1. 明确说明：实验机、仅 preview-frame、10–300 秒、无正式发布、无 EDL、无 native；
2. 输入 `TEST-PHASE-B-0.5.2-OFF`；
3. 输入实验机八位 camera_id；
4. 输入 backup/回滚确认；
5. 输入 duration（10–300，默认 20）。

拒绝、空输入、EOF、超时 → 退出，不写设备。

生成 `operator.json`，字段**必须精确**为：

```json
{
  "schema": 1,
  "phase": "B-adapter-acceptance",
  "profile": "<device profile>",
  "camera_id": "<8 uppercase hex>",
  "policy_sha256": "<phase-b-preview.json sha256>",
  "boot": "<current boot_id>",
  "nonce": "<32 lowercase hex>",
  "issued_at": <unix seconds>,
  "expires_at": <issued_at + duration, <= issued_at+300>,
  "operator_confirmed": true
}
```

host 不签 operator；它只能和当前 boot/camera/policy 匹配，由 target `approve()` 校验并一次性使用。

### 5.3 Staging

在一次性 root-owned `0700` staging 中：

- `/run/a5-2x/phase-b-controller-<nonce>/target.py`（固定 helper）
- `release.json` + `.sig`
- `phase-b-preview.json` + `.sig`
- `build.json` + `.sig`
- `sdk-example-preview-marker-0.1.0.tar.gz` + `.sig`
- `request.json`（schema、duration、operator、固定文件名/摘要）
- `operator.json`

要求：无 symlink、文件大小上限（helper/JSON ≤64KiB，marker ≤16MiB）、SHA 记录；不把项目私钥放进 staging；不在 `/data` 放长期文件。

### 5.4 启动 target helper

固定调用形态，无用户可控参数：

```text
adb -t <transport> shell /usr/bin/python3 -I -B /run/a5-2x/phase-b-controller-<nonce>/target.py
```

建议使用 host `subprocess.Popen` 保持 stdin/stdout，不得拼接 shell 字符串。helper 从自身目录读取固定 `request.json`。

### 5.5 Target helper 行为

1. 校验 `geteuid()==0`、root=`/`、目录/文件无 symlink、request schema。
2. 读取当前 boot/camera/policy/production policy/pending/native registry/hint/socket。
3. 调 `approve(root, release_raw, release_sig, policy_raw, policy_sig, build_raw, build_sig, operator, marker_path, marker_sig, key)`；`key` 来自 Foundation pinned key，不得由 request 提供。
4. 创建 `PreviewTestSession(root, approval)`，`start()`；输出一行：

```json
{"event":"START","session":"...","expires_at":...,"policy_sha256":"...","boot":"...","marker_sha256":"...","status":"running"}
```

5. 循环：
   - 每秒检查时间/expiry/session status；
   - 输出 `STATUS`（不包含私钥/token）；
   - 从 stdin 只接受 `status\n`、`stop\n`；
   - 未知命令立即 fail-closed；不执行 shell。
6. 收到 `stop`、EOF、到期、异常：`close()`；输出 `END`；清理 staging 中 helper 自有临时文件；不删除用户文件/媒体。
7. 不安装 marker 到 regular native ledger；不修改 `native-adapters.json`；结束前再次校验生产策略仍 false。

### 5.6 Host 停止/清理

- host 发送 `stop\n`，关闭 stdin，等待 `END`；超时则终止并只做只读复核；
- 检查：hint/socket/preview worker 消失，`pending=false`，生产 adapter 仍 false，regular native registry 仍空；
- 失败时保留日志/回执，不自动清理用户数据；不启动第二次会话，除非重新交互确认。

## 6. 失败/负向要求

必须实现测试并在代码中 fail-closed：

- 错误 operator 确认词/大小写/空白；
- 错误 camera_id / boot / policy SHA / version / cohort；
- 过期、未来时间、>300 秒、nonce 重放；
- 候选签名坏、marker SHA 错、extra adapter/slot、manifest 异常；
- 生产 adapter 非 false、pending、native 残留、hint/socket 已存在；
- stdin 传 `shell`、路径、未定义命令、超长行；
- host 断连/EOF/超时、target helper 异常；
- session 到期后 hint/socket/worker 清理；
- 结束后 production policy 不变、regular native ledger 不变。

每个失败都必须给出明确 reason，不能用“成功”或“部分成功”掩盖。

## 7. 测试与验收

### 离线

```sh
cd action5_enhance
A5_ZIG=/path/to/zig python3 -B -m unittest discover -s tests
python3 -B -m unittest discover -s capabilities/a5CLI
python3 tools/check-knowledge.py
```

要求：

- 全量测试不回归；原 347/333/14 基线至少保持；
- 新增 controller/target tests 通过；
- fixture 覆盖 start/status/stop/expiry/EOF/异常/cleanup；
- 负向测试不访问真实相机；
- `git diff --check`、候选 `verify-candidate.py`（如构建 target.4）；
- 独立 key 验签；target.3 字节不变。

### DSH 复核

- 审查 host/helper 是否真的没有绕过路径；
- 检查 operator/expiry/boot/policy 校验、stdin 白名单、staging 文件校验、cleanup；
- 跑全量测试、CLI、负向；
- 若签名/候选变化，独立验签并检查 Source freeze；
- 出具 review 回执；不自动上相机。

### 目标 Phase B（另立授权，不在本合约内）

只有 DSH review 通过、用户明确授权、候选 target.4（如代码变更）就绪后，才执行：
- 默认 OFF；
- 10–300 秒；
- preview marker；
- 双屏/清理/OEM 边界；
- 不做 JPEG/GUI/8ms/功耗宣称。

## 8. 版本与交付边界

- target.3 已签，不改；代码变化 → `1.1.0-target.4` test-only，仍 `publishable:false`。
- 本合约不生成正式候选、不做 Developer ID/公证、不公开。
- 不把 host CLI 当作生产入口；它是测试控制器。
- 不在本合约中实现 OEM renderer、JPEG/GUI/command/geometry adapters、性能/功耗测试。
- 不连接/不唤醒相机完成离线实现与测试。

## 9. 完成定义（Definition of Done）

Codex 交付时须满足：

1. host controller + target helper + tests + 文档齐全；
2. 无绕过参数/手写 hint/生产 adapter 修改；
3. 双端验签、operator/时限/boot/cohort/policy 校验全部实现；
4. 全量测试/CLI/负向/候选验证通过；
5. 源码提交干净；如构建候选，target.4 与 target.3 分离；
6. 交接 DSH 复核，附：
   - 修改文件清单；
   - 测试命令与结果；
   - 负向覆盖表；
   - 候选 SHA/验签；
   - 已知限制与未测项。

DSH 复核通过后，才进入 Phase B 真机授权讨论。
