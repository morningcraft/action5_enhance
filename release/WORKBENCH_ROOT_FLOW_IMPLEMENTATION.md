# Workbench 自研 root 路线代码实施记录

2026-12-01。代码分支 `feat/workbench-root-flow-20261201`，基线 `fc6819a`。实现计划的工作包 1–5 与文档 8。设备验收工作包 6–7 留给独立设备会话，当前代码没有继承手工 root 实验的设备验收结论。

## 2026-12-01 真机验收问题修复

设备验收方已通过实际 Workbench 会话完成 stock→D1／候选 ABL→Root，并提交了 cmdline 和服务回执。纯 UI 初始化、写入响应以及真实回滚仍独立验收。 [设备侧记录](../../action_reverse/action5/notes/evidence/2026-12-01_workbench_root_flow_device_acceptance/RESULT.md)

- 纳入设备侧已验证的 stdin 参数修正，目标命令使用 `adb shell -T /usr/bin/python3 -B -`。对本机组合移除 `-x`，避免进入交互 REPL。
- Python dispatch 的依赖 stdout 和原生 fd1 输出转入 stderr，最终 stdout 只输出一个 JSON。写入后状态整理失败时，只有 serial、固定摘要、回读或明确不变的双读备份均可证明结果，才返回带 session 的警告；旧路线若选择 userdata，也必须有其回读。restore 在写前保存防重标记。
- Node 按退出码、signal 和完整 JSON 验证结果。错误记录 action、输出字节数、脱敏流尾和本地日志，stdout 超限保留诊断并等待进程结束。UTF-8 跨块解码完整，普通 CLI 校验错误仍回传可读原因。日志目录 `Prep/logs`，目录 0700、文件 0600；模拟服务默认使用临时目录。
- 请求失败日志保留 method、path、Host、Origin、会话头存在性与长度、错误响应。未记录 token 值。favicon 单独返回 204，普通缺失资源返回 404。
- 页面显示 HTTP 状态和实际错误内容，只在明确过期会话的只读 GET 上刷新 token、重试一次。POST 不自动重试。持续错误和非 JSON 响应会结束加载提示，写后警告和会话保留可见。

修复版全量 Python 为 501 项（487 通过、14 便携条件跳过），Prep 236、Node 16、CLI 34 和四套浏览器通过。独立复核的恢复防重、UD 证明缺口已关闭。原现场没有完整 stdout 和失败 URL，这些触发来源仍需通过新日志确认。此代码回合没有连接相机。[修复回执与复验命令](../../action_reverse/action5/notes/evidence/2026-12-01_workbench_root_flow_fixes/RESULT.md)

## 路线与材料

默认仍是 `legacy-engineering`。显式选择 `self-built-engineering-2026-12-01` 后，使用候选 C ABL 和已验证 loader 的固定摘要，只需要两个用户本地文件。元数据见 [路线 manifest](../foundation/prep/manifests/self-built-engineering-2026-12-01.json)。路线 API 接受注册 ID，拒绝任意路径和替换新路线摘要的 manifest。页面显示本地材料目录、缺项和校验结果。

新路线从本次会话双读一致的 devinfo 生成 D1。长度、魔数、两个标志在任何 program 之前校验；只改两字节，保留其余内容。两标志已为 1 时跳过 devinfo 写入，其他组合拒绝。生成与原始摘要、候选摘要进入回执。新路线禁止 userdata，旧路线的现有行为保留。

任何后续失败都会尝试恢复原始 devinfo 和所有尝试写入的 ABL。即使写入只完成一部分或回读失败，也进入恢复。任一恢复失败则保留 loader，不自动 reset。会话回滚与原厂恢复继续分开，恢复使用来源会话路线对应的 loader。

## USB 与启动

主机读取 ioreg plist，失败时读文本，保留物理位置，从产品名提取真实相机序号和 EDL CID。通用 USB 序列号不会覆盖产品名身份。只读分类覆盖 ADB、fastboot、DJI 普通 USB 无 ADB、9008、900e、absent、其他 USB。macOS 授权提示仅来自有界日志关键词，工具不执行提权或主机服务控制。

新路线启动检查需要同机 Root ADB、四个原厂服务和准确的 `mp_state=engineering`、`androidboot.secure_debug=1`。矛盾、缺失或错误值均失败。cmdline 错误时不提供无效的服务修复。120 秒硬截止和 Python stdin 传输沿用 R1/R2 版本。

路线切换与写入绑定后台操作锁，写入请求核对页面看到的路线 ID。已有准备或尚待验收的启动会话不能切路线。GET USB 状态不占写锁。启动等待时每两秒只读观察，单请求运行，关闭或完成后停止，晚到结果不会覆盖新页面状态。Root 前能力包状态不可读时，准备动作仍继续进入启动验收。

## 验收与边界

离线测试、模拟 Firehose、真实宿主 stdin 管道、Root 前无能力包状态及浏览器点击的结果保存在 [研究仓回执](../../action_reverse/action5/notes/evidence/2026-12-01_workbench_root_flow/RESULT.md)。测试材料均为合成输入，源码只包含摘要、路线和生成规则，没有附带 ABL、loader、设备原始备份或用户 LUT。

```sh
PYTHONPATH=tests python3 -B -m unittest discover -s tests -p 'test_prep*.py'
DEVELOPER_DIR=/Library/Developer/CommandLineTools A5_ZIG=/本机/zig PYTHONPATH=tests python3 -B -m unittest discover -s tests
A5_PLAYWRIGHT=/本机/playwright-core/index.mjs node tests/workbench_root_browser.mjs
A5_PLAYWRIGHT=/本机/playwright-core/index.mjs node tests/workbench_edl_browser.mjs
A5_PLAYWRIGHT=/本机/playwright-core/index.mjs node tests/workbench_browser.mjs
```

本轮没有连接相机、执行真实 ADB/fastboot/EDL、主机提权、写分区或生成发行件。公开签名、跨固件、第二台设备与真实冷启动、stock→root→回滚均需要各自验收。候选非官方 ABL，PH2 签名未重签。此前 XBL 未强制校验的结果只覆盖那台实验机与配置。

最终全量 Python 为 493 项（479 通过、14 便携条件跳过），Prep 228 项、a5CLI 34 项通过，新 root／既有 EDL／既有工作台三套浏览器验收通过。独立后端和集成复核 PASS。对应日志和模拟截图已保存到研究仓回执。

## 设备验收接续

按原计划由设备验收方先保存目标机状态，再准备 stock 起点，使用工作台选新路线，核对两个材料摘要、D1 结果、Root/cmdline/服务与会话备份。首次先预览回滚计划，再由操作者决定真正回滚。第二台写入须另行明确授权。真实日志中的 USB 缺席或授权提示需要物理判断，不单凭它推断系统启动失败。

设备复验前关闭旧工作台终端，再启动当前源码，使用新打印的 127.0.0.1 地址打开。这样新页面、会话 token 和服务端属于同一实例。
