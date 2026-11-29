> **2026-11-29：Phase B/target.8 暂停**。compat 快照在 `spike/foundation-python-compat` @32cc52b；不合并/构建/上机。当前先做解锁/安装 Web 工作台。

# Phase B控制面离线验收与目标授权门

> 2026-11-24 target.6候选更新：仅把USB重连提示与显式版本门带入新Workbench，四包及marker与target.5原字节相同；下方target.5 Phase A/影像、安装修复和重启A/B均保留为历史证据，不代表target.6或Phase B已上机。target.6仍test-only/default OFF/不发布，须DSH独立复核，真机另授权。

> **2026-11-24 目标运行时阻塞**：target.6 Phase A冒烟通过；Phase B目标缺`mmap`/`resource`/`fcntl`，session未启动；target.7 WIP未解决。见`PHASE_B_TARGET_RUNTIME_BLOCKER.md`。
>
> **2026-11-24 更新**：target.5 Phase A/影像/重启 A/B 已完成；target.5 Workbench 安装状态已修复；target.6（仅 Workbench USB 提示）待 Codex 生成。Phase B 真机仍未授权/未执行；不要在本轮把 target.5 控制面结论当成目标已验。见 `CODEX_TARGET6_TASK.md`、`../action_reverse/action5/notes/evidence/2026-11-24_target5_phaseA/RESULT.md`。

2026-11-23。实现合同为`foundation/sdk/PHASE_B_CONTROL_CONTRACT.md`；本文件是Codex控制器的专属测试交接，不替代Lead的`PHASE_B_TEST_PLAN.md`或用户设备授权。

## 范围与入口

新test-only版本`1.1.0-target.5`；完整cohort为Foundation0.5.3 + a5CLI/photo-enhance/devtools-ui0.5.2，生产adapters默认OFF。P1修改了Foundation清理runtime，其他三包保持原字节；host/helper配套更新，旧target.4/0.5.2封存，不继承硬件通过。目标会话仅preview-frame和签名策略固定的sdk-example-preview-marker 0.1.0，不安装regular native包、不实现OEM/JPEG/GUI/工程/几何或性能功耗测试。

Workbench中的`workbench/Start-PhaseB.command`仅进入独立控制器，交互指定候选目录及独立可信公钥。`Start-Camera.command`仍只进入Phase A。也可在当前交互终端运行：

```sh
python3 workbench/phase_b_controller.py --candidate /local/target.6 --trusted-key /independent/action5-release.pub.pem
```

可信公钥需由独立来源核对SPKI；不能取候选自己的release-public.pem赋权。控制器只读公钥，绝不需要项目私钥。CLI没有yes/force/duration/hint/adapter/env/skip参数；非TTY拒绝，不可通过文件或管道预填确认。路径参数不是相机执行命令。

## 状态机与安全判据

1. host先独立验根release、全部声明工件摘要、Workbench中policy/build签名及marker签名；绑定版本/cohort/精确marker SHA和单一slot，签名helper必须与当前控制器配套字节一致。不执行候选脚本来验证候选。
2. 操作者选择实验机ID进行只读预检；DeviceHost按USB产品/拓扑与ADB transport匹配，不触碰其它设备。target读回自身boot、camera ID、架构、Foundation健康与登记文件、生产policy、native/pending/preview残留及data/run余量。
3. 精确输入TEST-PHASE-B-0.5.3-OFF、同一大写8位ID、BACKUP-AND-ROLLBACK-READY和10–300秒（回车20）。不修剪确认词空白，不接受大小写替代；交互过期退出。写入前重查boot/状态与实际容量。确认新鲜度用host monotonic，不用host wallclock；operator的issued_at/expires_at使用设备时钟，完整duration仍10–300秒。
4. 只在/run创建root-owned0700的一次性nonce目录，固定文件0600，记录SHA/大小；没有/data持久安装。先传不变签名材料，重查boot和确认新鲜度后才生成并一次写入operator/request，避免传输耗尽短会话时限。容量包含16MiB硬保留、实际stage、marker展开量与2MiB margin；/run另预留0.5.2运行时上限160MiB（单worker两份16MiB映射、最多4个client各两份16MiB映射），/data预留日志/journal reserve。不足则拒绝，不自动删除任何数据。
5. 仅固定python -I -B helper调用；helper验证固定目录/文件、当前设备及签名权限，再用Foundation pinned key调用approve。operator不由host签名；使用当前boot/设备/policy/nonce和限时确认，nonce一次性。
6. helper只接受status或stop行，每秒STATUS；EOF/期限/SIGTERM/异常关闭会话，不能执行shell。host核对START权威字段、监控有界JSON协议、主动停止/断连时关闭stdin并有界等待，未知状态不重试。
7. END之后host只读复核hint/socket/worker清理、pending false、生产policy及regular native ledger摘要未变。失败/不确定明确记录，不报告部分成功。不在传输失败时自动删除远端未知内容。

host收据放本机私有状态目录，包含版本、设备/boot、policy SHA、时限、事件及结束原因；不记录私钥、完整环境或认证token。target的nonce重放墓碑仅在/run当前boot下保留，非regular native账本。

## 离线验证

```sh
A5_ZIG=/local/zig python3 -B -m unittest discover -s tests
python3 -B -m unittest discover -s capabilities/a5CLI
python3 tools/check-knowledge.py
python3 tools/verify-candidate.py dist/target-test/Action5-1.1.0-target.6 --public-key release/keys/action5-release-ed25519-v1.pub.pem
```

新增host/target fixture须覆盖真实签名材料、固定helper、完整start/status/stop、expiry、EOF、SIGTERM/异常关闭、nonce重放与清理；错误确认/ID/boot/version/cohort/policy/签名/slot/manifest、pending/native/preview、容量不足、超长或未知stdin均拒绝。每项负向用假设备/独立测试key，不连接相机。复建仅新target.5 SourceZip，核对0.5.3baseline（只有Foundation升版）；旧target.4原字节保留。

## DSH复核与后续目标门

DSH独立审查双端验证、交互来源、固定路径/白名单、不可重放、失败关闭/超时清理与收据，跑测试并用独立公钥验新候选。复核通过后才向用户申请Phase B实机授权；本轮不连接/唤醒相机。

真实目标camera ID使用已绑定Linux configfs USB gadget的product字符串，不拿host请求当设备事实。**该机实际configfs路径、权限/枚举状态尚需目标只读核验**；没有可核对来源时必须拒绝，不能临时填ID、增加getprop猜测或绕过。这是实现与真实兼容性之间的目标门限。

0.5.2既有Phase A/重启结果不能证明本控制面已在目标Linux运行。目标libcrypto、进程/信号/断连清理、实际producer重绑定及双屏marker显示仍待验。worker运行/JSON事件不等于角标已在原厂显示路径出现；fixture耗时不等于8ms/功耗通过。不得手写hint、改native-adapters.json或用裸CLI代替会话，也不得公开发布。


清理与授权时限分开：adapter lease不超过300秒，C bridge也按boot/expiry失效；host在到期后共用一份90秒cleanup grace（不重复等待另一份90秒；强制结束本机ADB子进程后的OS reap另限3秒），覆盖0.5.2 broker/loader/executor/writer的有界关闭及只读hash复核，不延长adapter授权。helper先cancel/bounded join Foundation timer，避免两个close同时清同一资源。实际wall-clock expiry+活跃broker client以及并发timer快照回归必须通过，不能只用假时钟代替。


## P1/P2修正（2026-11-24）

worker的killpg遇EPERM/ESRCH，只有本Popen的wait确认已退出/reap才按退出处理；活进程权限错误保留，不盲目吞掉。abort/close以同一锁串行化poll/kill/reap/资源关闭，避免重复FD/scratch清理。新Foundation0.5.3必须先独立Phase A验收，不得继承0.5.2的照片/重启结果。

设备probe返回device_unix_time与device_monotonic。host记录本地monotonic采样前后，RTT超过5秒或缺失/非有限时间拒绝；最终签发时样本超过2秒拒绝。多次样本比较设备wall/mono增量及host mono范围，超过2秒进度偏差拒绝。静态host/device偏差（包括已观察约14秒）不影响operator期限；不调整任何时钟，不扩大300秒。host的START/END等待全用monotonic映射，target仍按设备wall核验，并额外以monotonic截止防止wall回拨延长session。日志中的clock_offset_seconds只供诊断，不作为授权来源。

P1须验证退出未reap、真实worker crash、并发重复close，无stderr/后台线程PermissionError；P2须验证±14秒时10秒lease不因host偏差缩水、时钟缺失/跳变/慢采样拒绝、target wall回拨仍按mono关闭。最终回执需包括完整测试与原生worker矩阵重复运行的无线程异常记录，再交DSH独立复核。无相机授权。


精确版本与代码校验的原子性：target helper在读取已安装runtime、导入和approve之前先取得同一four-package lifecycle lock，并把已持有FD移交PreviewTestSession；锁内再次核对签名授权的精确cohort、pending/native及production exact OFF，随后才启动worker。签名approval保留不可变cohort，SlotManager也复查，不以Foundation>=0.5.2替代精确绑定。导入前和批准后的正常包切换都必须被锁阻止或在worker/hint/socket创建前拒绝。
