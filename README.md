# Action 5 Enhance

本地评审版本包含 Foundation、a5CLI、可选的 photo-enhance 和 devtools-ui。固件 profile 为 Action 5 Pro `ac204-b4deabe-5.15.123-ab602`。包为 Linux ARM64，开发与离线验收可在 macOS 运行。

## 构建与离线验收

需要 Python 3.10+ 和 Zig 0.16.0。命令中的 `zig` 可换成该版本编译器的绝对路径。构建仅使用此目录的源码、Python 标准库和 Zig 工具链。

```sh
python3 tools/build.py --zig zig --output dist/workbench-acceptance
A5_ZIG=zig python3 -B -m unittest discover -s tests -v
python3 -B -m unittest discover -s capabilities/a5CLI -v
```

`dist/workbench-acceptance/build.json` 记录 profile、协议、编译器版本及四个归档的 SHA-256。出厂文件在 fixture 中用合成内容和指纹代替。

```sh
test_area=$(mktemp -d)
python3 tools/lifecycle.py --fixture "$test_area/device" init
python3 tools/lifecycle.py --fixture "$test_area/device" install dist/workbench-acceptance/a5-foundation-*.tar.gz dist/workbench-acceptance/a5CLI-*.tar.gz
python3 tools/lifecycle.py --fixture "$test_area/device" boot
python3 tools/lifecycle.py --fixture "$test_area/device" status
python3 tools/lifecycle.py --fixture "$test_area/device" uninstall a5CLI foundation
```

遇到中断可用同一入口的 `recover`。已完成和已恢复的文件事务会留下独立回执。照片包首装目录为空。已装照片能力后，用户可在内置存储的 A5Enhance/LUT 放入自备 CUBE，使用机身 LUT 菜单重扫。

## 运行边界

生命周期入口执行模拟设备上的真实文件事务，并执行包内启动校验。模拟原厂服务只提供健康应答。双屏测试采用已安装的 a5CLI 请求代码和同一份 C 响应源码，通过两个模拟 GUI 进程检验两路回执及清理。

a5CLI 机内目录的可执行文件是 `a5CLI/a5CLI`，`bin/a5cli`、`bin/c5` 及旧位置 `c5` 为命令别名。主机脚本、屏幕转码和回归测试随源码提供。

设备端 systemd、原厂 GUI、双屏 ScreenView 和实拍已在 FF23 验证。Workbench 已使用新协议验证默认安装、签名导入、安装、卸载和恢复。独立相机适配层待本阶段实机验收。正式发行签名与分发审计后置。

[源文件清单](RELEASE_ALLOWLIST.csv) · [许可说明](NOTICE.md)

## 实验机验收入口

`tools/camera_acceptance.py` 是本地验收入口，使用已经具备 Root ADB 的 FF23 实验机，并按当前 Mac USB 拓扑与 ADB transport 双重匹配。物理适配层复用本地旧工作区的受控停启和 SDK 健康检查。每次写入由设备本地 systemd 任务执行，持久记录回执；重连后可按同一验收目录读取状态。恢复须先撤下新包，再还原同卷隔离的 rc.27 文件和服务项。

本轮兼容了 rc.27 恢复大师 LUT 后留下的旧启动校验值。保留原清单和实际 LUT 字节，仅对照隔离前已记录的 SHA-256 更新五个资源的校验值。其他清单条目出现差异会拒绝继续。


## Workbench 本地候选

运行 `node tools/build-workbench-review.mjs` 生成两个本地 ZIP。工作台仅内置 Foundation 与 a5CLI，配套可选包 ZIP 提供 photo-enhance、devtools-ui 和配套签名。两份 ZIP 使用同一批验收公钥。解压后运行 `workbench/Start-Offline.command` 进入模拟设备。详见 [开始使用](workbench/QUICKSTART.md)。

工程界面包按需加载，与照片包共用原厂 GUI 事件入口。两包共存时 Foundation 至少 0.4.2，照片包至少 0.4.1。已装早期照片包的目标需要先导入相应新版，工作台在确认前展示同一事务中的依赖升级。


## 知识库与 SDK

从 [Action 5 知识库](knowledge/README.md) 查看目标准入、系统管线、能力、证据和保护边界。二次开发从 [SDK](foundation/sdk/README.md) 和 [example-health](examples/example-health/README.md) 开始。示例在独立目录以签名工具包安装。


## M5 本地候选

`tools/build-candidate.py` 根据已验四包基线生成 Workbench ZIP、macOS App DMG、独立能力包与完整源码包，并签署所有包与总清单。复建和核验见 [REPRODUCE.md](REPRODUCE.md)。按包回退通过当前设备持久事务恢复上一次包状态，另有处理中断操作的恢复入口。
