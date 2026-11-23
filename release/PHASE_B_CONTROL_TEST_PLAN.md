# Phase B控制面离线验收与目标授权门

2026-11-23。实现合同为`foundation/sdk/PHASE_B_CONTROL_CONTRACT.md`；本文件是Codex控制器的专属测试交接，不替代Lead的`PHASE_B_TEST_PLAN.md`或用户设备授权。

## 范围与入口

新test-only版本`1.1.0-target.4`；四包仍0.5.2，生产adapters默认OFF。host controller、固定target helper属于Workbench控制面，不修改Foundation载荷，不重签target.3。目标会话仅preview-frame和签名策略固定的sdk-example-preview-marker 0.1.0，不安装regular native包、不实现OEM/JPEG/GUI/工程/几何或性能功耗测试。

Workbench中的`workbench/Start-PhaseB.command`仅进入独立控制器，交互指定候选目录及独立可信公钥。`Start-Camera.command`仍只进入Phase A。也可在当前交互终端运行：

```sh
python3 workbench/phase_b_controller.py --candidate /local/target.4 --trusted-key /independent/action5-release.pub.pem
```

可信公钥需由独立来源核对SPKI；不能取候选自己的release-public.pem赋权。控制器只读公钥，绝不需要项目私钥。CLI没有yes/force/duration/hint/adapter/env/skip参数；非TTY拒绝，不可通过文件或管道预填确认。路径参数不是相机执行命令。

## 状态机与安全判据

1. host先独立验根release、全部声明工件摘要、Workbench中policy/build签名及marker签名；绑定版本/cohort/精确marker SHA和单一slot，签名helper必须与当前控制器配套字节一致。不执行候选脚本来验证候选。
2. 操作者选择实验机ID进行只读预检；DeviceHost按USB产品/拓扑与ADB transport匹配，不触碰其它设备。target读回自身boot、camera ID、架构、Foundation健康与登记文件、生产policy、native/pending/preview残留及data/run余量。
3. 精确输入TEST-PHASE-B-0.5.2-OFF、同一大写8位ID、BACKUP-AND-ROLLBACK-READY和10–300秒（回车20）。不修剪确认词空白，不接受大小写替代；交互过期退出。写入前重查boot/状态与实际容量。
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
python3 tools/verify-candidate.py dist/target-test/Action5-1.1.0-target.4 --public-key release/keys/action5-release-ed25519-v1.pub.pem
```

新增host/target fixture须覆盖真实签名材料、固定helper、完整start/status/stop、expiry、EOF、SIGTERM/异常关闭、nonce重放与清理；错误确认/ID/boot/version/cohort/policy/签名/slot/manifest、pending/native/preview、容量不足、超长或未知stdin均拒绝。每项负向用假设备/独立测试key，不连接相机。复建仅新target.4 SourceZip，核对0.5.2baseline；旧target.3原字节保留。

## DSH复核与后续目标门

DSH独立审查双端验证、交互来源、固定路径/白名单、不可重放、失败关闭/超时清理与收据，跑测试并用独立公钥验新候选。复核通过后才向用户申请Phase B实机授权；本轮不连接/唤醒相机。

真实目标camera ID使用已绑定Linux configfs USB gadget的product字符串，不拿host请求当设备事实。**该机实际configfs路径、权限/枚举状态尚需目标只读核验**；没有可核对来源时必须拒绝，不能临时填ID、增加getprop猜测或绕过。这是实现与真实兼容性之间的目标门限。

0.5.2既有Phase A/重启结果不能证明本控制面已在目标Linux运行。目标libcrypto、进程/信号/断连清理、实际producer重绑定及双屏marker显示仍待验。worker运行/JSON事件不等于角标已在原厂显示路径出现；fixture耗时不等于8ms/功耗通过。不得手写hint、改native-adapters.json或用裸CLI代替会话，也不得公开发布。


清理与授权时限分开：adapter lease不超过300秒，C bridge也按boot/expiry失效；host在到期后最多再给90秒cleanup grace，覆盖0.5.2 broker/loader/executor/writer的有界关闭及只读hash复核，不延长adapter授权。helper先cancel/bounded join Foundation timer，避免两个close同时清同一资源。实际wall-clock expiry+活跃broker client以及并发timer快照回归必须通过，不能只用假时钟代替。
