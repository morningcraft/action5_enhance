# Workbench EDL 安全流程实施与交接

> 2026-12-01 目标 stdin 参数已按设备对照改为 `adb shell -T /usr/bin/python3 -B -`。下文 R2 的 `-x` 是此前离线版本，最新修复见 [Root 流程实施记录](WORKBENCH_ROOT_FLOW_IMPLEMENTATION.md)。

2026-11-29，分支 `fix/workbench-edl-safe-flow`。从 `feat/public-workbench@63651ec` 创建，该提交包含任务书指定的 `79903b6`。LUT 默认开关的 `56e64c7` 为独立分支，本次不合入该功能代码。

## 2026-11-30 DSH 复核 R1／R2 修复

- R1 去掉活动槽固定为 B 的假设。两槽都先做两遍备份，记录每次尝试写入，在任一阶段失败时按最后触碰顺序恢复所有尝试过的 ABL 槽，包括部分写入、写后回读失败。某槽回滚失败仍继续恢复另一槽，保留 loader 并禁止自动复位。回执的 active_slot 明确为 unknown，未声称读取过活动槽。
- R2 将 SNAPSHOT_SCRIPT 和 REPAIR_SCRIPT 改为固定的 `adb shell -T -x /usr/bin/python3 -B -`，脚本放在 stdin。原有 root 检查、超时与结果校验保留。真实主机子进程验证两段原始脚本及更大 Unicode 载荷的字节长度与 SHA-256，目标机执行仍留待 DSH 真机验收。

本轮全量 467 项（453 通过、14 条件跳过）、针对性回归 85 项及 EDL 浏览器通过，独立复核 R1／R2 PASS。

[本轮回执](../../action_reverse/action5/notes/evidence/2026-11-30_workbench_edl_r1_r2/RESULT.md)

## 行为

- 默认准备只处理设备引导相关分区，userdata 不读、不备份、不自检、不写入。显式 include 需要材料完整、单独输入相机序列号。两种就绪状态和已装扩展的观察结果在页面可见。
- `devinfo` 自生成合同仍未给出，沿用任务书允许的校验文件 fallback。已知字段和设备高熵区均未推测或改造。ABL、loader 与用户素材始终留在本地。
- 写入回执和启动回执分开。页面自动进行最长 120 秒启动确认；失败保留会话及诊断，重新检测不触发写入。同机身份通过物理 USB 与 ADB transport 绑定。
- 原厂启动修复有固定文件允许清单，保存字节与摘要后才停用残留 Foundation 服务配置。修复采用持久进度日志，中途所有 drop-in 已重命名时仍可继续收尾。修复后重查服务、PID、启动文件，并记录 remount ro 结果。
- 会话回滚可恢复本次备份中的工程引导。原厂恢复需要用户明确提供同机原始清单，并拒绝已知工程 ABL。计划展示后才能确认，来源变化、选项变化和计划重放均被拒绝。
- 主机端改变进度或设备状态的操作共享排他锁。只读状态不会写回过时的步骤，避免另一个进程清掉已完成的准备记录。

## 离线验证

所有测试使用本机临时目录、合成材料与虚拟 Firehose。此轮没有探测或连接相机，没有生成发行 ZIP，没有变更已签产物。

```sh
PYTHONPATH=tests python3 -B -m unittest tests.test_prep_edl tests.test_prep_bridge tests.test_prep_restore tests.test_prep_images tests.test_prep_boot
DEVELOPER_DIR=/Library/Developer/CommandLineTools A5_ZIG=/本机/zig PYTHONPATH=tests python3 -B -m unittest discover -s tests
A5_PLAYWRIGHT=/本机/playwright-core/index.mjs A5_EDL_SCREENSHOTS=/本机/截图目录 node tests/workbench_edl_browser.mjs
A5_PLAYWRIGHT=/本机/playwright-core/index.mjs node tests/workbench_browser.mjs
```

完整 Xcode 在本机仍待确认许可，回归使用已安装的独立 Command Line Tools，并通过 `A5_ZIG` 指向已有 Zig 0.16.0。测试环境变量只用于这些进程。

浏览器验收覆盖材料与数据保护、启动 pending → ok、恢复计划不写入、确认后一次恢复、已用计划拒绝重放、userdata 二次序列号缺失拒绝、needs_replug，以及 startup repair → repaired。原厂修复的目标 Python 脚本还在沙箱文件系统中直接执行，覆盖原字节备份、固定范围、恢复只读失败、所有 drop-in 重命名后的续作。

[本轮结果与截图](../../action_reverse/action5/notes/evidence/2026-11-29_workbench_edl_safe_flow/RESULT.md)

验证结果为全量 Python 460 项（446 通过、14 便携条件跳过），重点用例 150 项、a5CLI 34 项。既有工作台与新 EDL 浏览器两套点击验收通过，截图和完整日志已保存到研究仓的本轮回执。源码允许清单与 host 封包引用检查通过，生产 host 清单包含 boot.py，fixture bridge 仅作为源码测试材料。

独立离线复核为 PASS。此前发现的 USB/ADB 绑定、截止后误成功、工程 ABL 被标原厂、修复中断续作、状态锁竞态均已关闭，未发现剩余阻断项。

## DSH 后续验收

在已授权实验机上先保存 LUT、配置及当前工程状态。由普通 USB 确认身份，进入 9008 后用新工作台执行默认 skip。检查同机 ADB root、四个原厂服务、已装四包及取景，验证旧 `/data` 保留。接着只预览会话回滚，核对来源、分区、摘要和数据选择，再由 DSH 决定真实恢复验收。新 EDL 路径仍需实际验证，离线通过不外推锁定设备或不同固件。

原厂恢复后若量产引导不提供 ADB，自动 Root ADB 检查无法确认完整开机，页面保留待现场确认状态。devinfo 自生成、未解锁设备验证、正式发行与签名均有独立后续工作。
