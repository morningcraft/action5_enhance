# Workbench 自研 root 路线 · 真机验收问题与修复任务（2026-12-01）

> 对象：`/Users/raven/dev/action5_enhance`  
> 分支：`feat/workbench-root-flow-20261201`  
> 基线提交：`434923a`（feat(workbench): add explicit self-built root preparation flow）  
> 本文来自实验机 `0799FF23` 的真实 Workbench 验收，不是 fixture 推断。  
> 代码实施会话不连接相机、不执行 EDL/ADB；设备动作仍由独立设备验收会话完成。

---

## 0. 本次真机验收结果摘要

实验机已用 Workbench 从 stock 完成以下真实写入：

- 起点：
  - `abl_a` / `abl_b` = 原厂 `c7e1b5c33a4ef860e5f8085cba5340694c93f1a56b79b25a667a5a1a296cb469`
  - `devinfo` = 锁定 baseline `143869c499a7e878fbeab756e9c53074195770cc41d6d0d10e45c043141389a3`
  - 普通 USB 可识别，无 ADB
- Workbench 路线：`self-built-engineering-2026-12-01`
- Workbench 会话：
  `/Users/raven/Library/Application Support/Action5 Workbench/Prep/sessions/prepare-20261201-010511`
- 产生的真实结果：
  - D1：`143869...` → `68a2e0f4a665a739e38418b5384c1b8f8c942c067d64fb150854d489ed15862d`
  - ABL a/b：`b5c0cebac4b685184f04387e462776d74bdabcc37e5d4793cf1f3ff1f1280734`，写入/回读 verified
  - userdata：未写
- 冷启动后：
  - `uid=0(root)`
  - `mp_state=engineering`
  - `androidboot.secure_debug=1`
  - `dji_system/dji_camera3/adbd/usb` 全部 active
  - Workbench 的 `verify_root` 最终为 `ok`

但 Workbench 自身存在三个问题，导致“纯 UI 全流程无错误”的目标尚未达到。

---

## 1. 问题一（P0）：真实相机的 `adb shell` stdin 传输参数错误

### 现象

Workbench 的启动验证在真实相机上一直失败/超时，`verify-boot` 返回：

```json
{
  "status": "needs_replug",
  "reason": "dji-normal-no-adb",
  "message": "请重插普通数据线，唤醒相机并选择仅充电，再重新检测启动；不会重复写入。"
}
```

但相机实际：

- ADB 正常
- `uid=0`
- 四服务 active
- cmdline 正常

### 根因

`foundation/prep/bridge.py` 的 `adb_shell(..., input_text=...)` 原参数：

```text
adb -t <transport> shell -T -x /usr/bin/python3 -B -
```

真实 adb 中 `-x` 不是这里可用的 stdin 选项，会被转发到远端 shell，导致 Python 进入交互式 REPL：

```text
Python 3.10.13 ...
>>> >>> ...
```

`SNAPSHOT_SCRIPT` 被逐行喂给 REPL，既没有按脚本完整执行，也不会正确退出；最终超时，Workbench 误判为“无 ADB/需重插”。

### 实测对照

在实验机 0799FF23 上：

```sh
# 错误：进入 REPL，挂起
printf 'import os,sys; print("hello",os.geteuid()); sys.exit(0)\n' \
  | adb -t 9 shell -T -x /usr/bin/python3 -B -

# 正确：正常输出
printf 'import os,sys; print("hello",os.geteuid()); sys.exit(0)\n' \
  | adb -t 9 shell -T /usr/bin/python3 -B -
```

另外：

```sh
# 把 SNAPSHOT_SCRIPT 放到文件后执行，正常
adb -t 9 push /tmp/a5-boot-snapshot.py /data/local/tmp/
adb -t 9 shell '/usr/bin/python3 -B /data/local/tmp/a5-boot-snapshot.py'
```

### 建议修复

`foundation/prep/bridge.py`：

```python
if input_text is not None:
    if command != boot.PYTHON_STDIN:
        raise BridgeError('stdin execution requires the fixed target Python command')
    # adb 的 -x 不是 stdin 选项；-T 已经提供无 PTY 的 stdin 管道。
    arguments = ['shell', '-T', '/usr/bin/python3', '-B', '-']
else:
    arguments = ['shell', command]
```

当前工作区已做这个修改（未提交）：

```diff
-        arguments = ['shell', '-T', '-x', '/usr/bin/python3', '-B', '-']
+        arguments = ['shell', '-T', '/usr/bin/python3', '-B', '-']
```

### 测试修改

`tests/test_prep_adb_stdin.py` 原先锁定了错误参数：

- 期望 `['adb', '-t', '7', 'shell', '-T', '-x', '/usr/bin/python3', '-B', '-']`
- 应改为 `['adb', '-t', '7', 'shell', '-T', '/usr/bin/python3', '-B', '-']`
- `reply['args']` 断言相应从 `[-6:]` 改为 `[-5:]`

### 验收

- 离线测试：
  ```sh
  cd /Users/raven/dev/action5_enhance
  PYTHONPATH=tests python3 -B -m unittest discover -s tests -p 'test_prep*.py'
  ```
- 当前工作区结果：228 项通过。
- 真实相机：`verify-boot` 应返回：
  - `status=ok`
  - `root=true`
  - `cmdline_valid=true`
  - 四服务 active
  - `complete=true`

---

## 2. 问题二（P0）：Workbench UI 显示“设备准备工具没有返回 JSON 回执”，但实际写入成功

### 现象

点击 Workbench 的“备份并准备工程模式”后：

- 浏览器收到：
  ```json
  {"error":"设备准备工具没有返回 JSON 回执。"}
  ```
  HTTP 400
- 但真实会话 `receipt.json` 是：
  ```json
  {
    "ok": true,
    "devinfo_generated": true,
    "writes": {
      "abl_a": {"verified": true, "sha256": "b5c0ce..."},
      "abl_b": {"verified": true, "sha256": "b5c0ce..."},
      "devinfo": {"verified": true, "sha256": "68a2e0f4..."}
    },
    "reset_ack": true
  }
  ```

### 影响

- 用户会误以为写入失败，可能重复点击/重复写入。
- 实际已经写入成功，且 `prepare-state.json` 最终记录了 `prepare=ok`。
- 这是高风险误报，必须修复。

### 当前证据

- 会话：
  `/Users/raven/Library/Application Support/Action5 Workbench/Prep/sessions/prepare-20261201-010511`
- 会话回执：
  `receipt.json`，`ok=true`
- 写入已 verified，reset ACK true
- 前端错误由 `workbench/local-server.mjs` 的 `prepBridge()` 返回。

### 建议修复

#### 2.1 先让错误可诊断

`workbench/local-server.mjs` 的 `prepBridge()` 在 `JSON.parse(output)` 失败时，当前只返回：

```js
reject(new Error(stderr || "设备准备工具没有返回 JSON 回执。"))
```

要求：

- 保留 `child` 的退出码；
- 保留 `stdout` 尾部（脱敏、限长）；
- 保留 `stderr` 尾部；
- 写到一个本地 prep 日志（例如 `Prep/logs/prep-<timestamp>.log`）；
- 返回错误中带：
  - action
  - exit code
  - stdout 是否为空
  - stdout 最后 500 字符
  - stderr 最后 500 字符

**不要返回原始完整 stdout**（可能包含设备/路径信息），但要足以定位。

#### 2.2 检查 bridge 的 stdout

`foundation/prep/bridge.py` 的约定是“stdout 只输出一个 JSON 对象”。

需要确认：

- `main()` 的 `print(json.dumps(...))` 是否是最后一次写 stdout；
- `edl`/`usb_state`/依赖探测是否有可能写 stdout；
- `bridge` 是否在成功 session 之后因 `prepare.status()` 或其他后续步骤抛异常，导致 `main` 打印错误/不打印；
- 子进程是否被 **signal**/SIGPIPE 提前终止；
- `local-server` 是否在解析前把 stdout 截断/清空。

建议增加一个仅开发模式的 `--receipt-json` 或让 bridge 在解析失败时也输出：

```json
{"ok": true, "warning": "post-session status failed", "session": "...", "receipt": {...}}
```

但不能用“返回成功”掩盖真正的写入失败；需要根据 `receipt.ok` 和回读字段判断。

#### 2.3 写入成功后的错误处理

若 EDL 会话已经产生 `receipt.ok=true`，但后续 `prepare.status` 或回执整理失败：

- 不应把整个 unlock 作为“无回执”失败；
- 应返回“写入成功、后续状态整理失败”，并保留 session；
- UI 不应允许重复点击 unlock，应该引导检查启动/回滚。

#### 2.4 回归测试

- 添加一个 local-server 单测/fixture：
  - bridge stdout 为空 → 错误包含 raw 信息；
  - bridge stdout 为合法 JSON 但 exit code 非 0 → 错误包含详情；
  - bridge stdout 正常 → 200；
  - 写入成功但 session 后处理失败 → 保留 session 且不误导为未写入。

---

## 3. 问题三（P1）：Workbench 页面初始化 403，“正在读取设备准备状态…”卡住

### 现象

真实 Workbench 页面加载后：

- 页面顶部/控制台出现：
  ```text
  Failed to load resource: the server responded with a status of 403 (Forbidden)
  ```
- “设备准备”面板一直显示：
  ```text
  正在读取设备准备状态…
  ```
- 同一时刻，用页面里的 session token 直接请求：

  ```sh
  TOKEN=$(curl -s http://127.0.0.1:55854/ | sed -n 's/.*name="a5-session" content="\([^"]*\)".*/\1/p')
  curl -H "x-a5-session: $TOKEN" http://127.0.0.1:55854/api/prepare
  ```

  返回 200，内容正常。

### 影响

- 页面看似不可用，但后端 API 正常；
- 真实用户可能直接放弃或误判设备/工具故障；
- 目前只能直接用 API 完成验收，Workbench UI 未达到验收标准。

### 建议修复

1. 在 `local-server.mjs` 增加失败请求日志：
   - method、path、Host、Origin
   - `x-a5-session` 是否存在、长度
   - 返回状态和错误 JSON
2. 在 `web/app.js` 的 `request()` 中，把 HTTP 错误 body 原样显示到 `#message`，而不是让页面停在“正在读取…”：
   - 例如“API 403：Invalid Workbench session / Invalid loopback request”
3. 检查以下可能：
   - `authority` 初始化时序：`server.listen` 回调才设置 `authority`，页面加载前是否已有请求？
   - 页面 token 与 server token 是否一致；
   - 浏览器 Host/Origin 是否为 `127.0.0.1:<port>`；
   - `local-server` 是否有多实例/旧端口残留；
   - `app.js` 是否在 `fetch` 中带上 meta token；
   - CSP 是否拦截了任何请求。
4. 增加一个 Playwright/真实浏览器测试：
   - 直接打开真实 Workbench；
   - 断言 `#prepare-summary` 不再停在“正在读取…”；
   - 断言没有任何 403；
   - 记录失败的 URL/状态/响应 body。

---

## 4. 已完成的设备侧证据（供修复对比）

- Workbench 会话 receipt：
  `action5/notes/evidence/2026-12-01_workbench_root_flow_device_acceptance/workbench-session-receipt.json`
- Workbench 状态（verify 后）：
  `action5/notes/evidence/2026-12-01_workbench_root_flow_device_acceptance/workbench-state-after-verify.json`
- 修复后 bridge verify 输出：
  `action5/notes/evidence/2026-12-01_workbench_root_flow_device_acceptance/bridge-verify-fixed.json`
- 验收记录：
  `action5/notes/evidence/2026-12-01_workbench_root_flow_device_acceptance/RESULT.md`

验证后的真实结果：

- `root=true`
- 四服务 active
- `cmdline_valid=true`
- `mp_state=engineering`
- `androidboot.secure_debug=1`

---

## 5. 交付要求

代码修复会话完成后应提供：

1. 修复 diff；
2. 上述 228 项 Prep 测试通过；
3. 新增 local-server/浏览器回归测试；
4. 在 fixture/真实本地页面上证明：
   - `adb shell` stdin 不再挂起；
   - unlock API 成功时不再返回 400；
   - 页面初始化无 403、不再卡“正在读取…”；
   - 写入成功但后处理失败时，不会误导为未写入；
5. 不在代码会话中操作相机、EDL、ADB 写分区；真机复验由设备验收会话完成。

## 6. 设备验收会话下一步

代码修复完成后：

1. 实验机保持当前 root 状态或恢复 stock；
2. 用 Workbench UI 完整走一次 stock → root；
3. 验证无 400/403、D1/ABL/root/cmdline/四服务；
4. 测试 Workbench 会话回滚（需要 9008）；
5. 全部通过后，才考虑第二台 `A535E1B8`，且需用户明确授权。

## 7. 当前工作区未提交变更

截至本文生成时：

```text
foundation/prep/bridge.py
tests/test_prep_adb_stdin.py
```

已有真实相机验证所需的本地修复；请代码实施方审查、复现并纳入正式提交，不要直接假设当前工作区即为干净基线。

