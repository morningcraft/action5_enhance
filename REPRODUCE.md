> **SD4当前源码**：四包0.5.1、Workbench候选1.1.0-rc.1。新输出目录默认`dist/sdk-sd4`，逐归档比对[0.5.1基线](release/native-sdk-baseline-0.5.1.json)。签名使用[项目长期身份](release/SIGNING.md)，正式候选拒绝脏树/隐式测试key；验证须明确传入独立公钥。旧0.4/0.5.0基线文件与候选不覆盖，以下旧阶段命令按对应源码版本理解。

> **2026-11-22 SD3 源码版本提示**：当前 `tools/build.py` 生成四包0.5.0，重建输出请用新目录（默认 `dist/sdk-sd3`）；对应摘要在 [native-sdk-baseline.json](release/native-sdk-baseline.json)。执行 `python3 tools/compare-baseline.py release/native-sdk-baseline.json <新构建目录>`。下方 M5/rc.5/rc.6 流程属于历史候选；复刻旧0.4字节须使用其已冻结源码快照/对应提交，不能拿当前SDK源码与旧 `verified-baseline.json` 比较。SDK稳定后由Lead统一生成新候选源码包，本轮没有重签旧候选。

# 候选复建与独立核对

候选宿主为 macOS，需本机 Node.js 22、Python 3.10 及以上和 ADB。构建机额外准备 Zig 0.16.0。签名验证需要 Node.js 的标准 crypto 模块，构建和运行均使用 Python/Node 标准库。浏览器验证另使用开发者本地 Chrome 与 Playwright，可通过 A5_PLAYWRIGHT 和 A5_CHROME 指定位置。

## 独立核对

公钥应通过你已确认的来源获取。请把 release-public.pem 的 SPKI SHA-256 与你保存的候选回执核对。随后运行源码包里的工具。

```sh
python3 tools/verify-candidate.py /path/to/candidate --public-key /path/to/confirmed-release-public.pem
```

该命令用指定公钥验证 release.json.sig，再核对清单声明的每个成品大小、摘要及独立能力包签名，最后递归扫描 ZIP、tar.gz 和 ELF。

## 源码复建

```sh
python3 tools/build.py --zig /path/to/zig-0.16.0 --output /tmp/rebuilt-packages
python3 tools/compare-baseline.py /path/to/candidate/build-baseline.json /tmp/rebuilt-packages
python3 tools/build-warm-runtime.py --zig /path/to/zig-0.16.0 --output /tmp/liba5_warm_reload.so
python3 tools/check-knowledge.py
```

build-baseline.json 保存这四包的实际 SHA-256。相机安装载荷按该基线比较，源码包里含对应自有 C、汇编、Python 和构建脚本。生成新的本地候选时，从解压后的完整源码运行候选工具，输出目录需全新。

```sh
python3 tools/build-candidate.py --zig /path/to/zig-0.16.0 --packages /tmp/rebuilt-packages --output /tmp/action5-local-candidate
```

新签名身份会造成公钥、签名和外层归档不同。四个相机包按 baseline 独立比对。安装器另带一个自有 ARM64 启动适配库，可从 warm_bootmode.c 重建，按 component-inventory.json 的 installer-runtime 记录核对摘要。对应源码清单的摘要同时绑定在 release.json 的 source_tree_sha256。测试私钥仅在创建期间保存在独立临时目录，退出后不保留在候选中。正式发行密钥由持有者另行管理。

## 安装、回退与恢复

先运行工作台的 Start-Offline.command，确认同样的导入和事务流程。相机已授权连接并匹配 profile 后，用 Start-Camera.command 输入机身八位标识，选择本地能力包和对应 .sig 文件。候选已绑定本批公钥，也支持明确选择的开发者公钥。

“检查回退方案”从该相机自己的已提交事务中恢复所选包前一次状态。首次安装可撤回，卸载也可恢复。界面会先列出回退后的版本和依赖是否满足。其他包及用户设置保留。发生进程中断则先用“恢复中断操作”回到这次操作前状态，等待状态读回再决定是否重试。

## 服务热重载的电源边界

工作台仅在相机已正常唤醒、空闲和双屏亮着时接受服务重载。同一次内核启动内，以 /run 临时凭据授权后屏 GUI 的首次启动原因读取，避免把日常热重载误判为充电开机。凭据绑定进程和调用位置，最多20秒且仅消费一次；事务完成撤销临时启动入口。前屏沿用原厂状态同步。真实重启不携带这些凭据，正常充电和开关机保持原厂入口。过期或中断的启动入口退回原厂行为。

中断恢复在相机仍健康时重新检查空闲与双屏；消费者停止时只接受与本次开机及挂起事务快照完全匹配的恢复凭据。临时启动命令必须在停止服务前通过 systemd 实际入口核对。
