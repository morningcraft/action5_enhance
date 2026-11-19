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
python3 tools/check-knowledge.py
```

build-baseline.json 保存这四包的实际 SHA-256。相机安装载荷按该基线比较，源码包里含对应自有 C、汇编、Python 和构建脚本。生成新的本地候选时，从解压后的完整源码运行候选工具，输出目录需全新。

```sh
python3 tools/build-candidate.py --packages /tmp/rebuilt-packages --output /tmp/action5-local-candidate
```

新签名身份会造成公钥、签名和外层归档不同。四个相机包按 baseline 独立比对。测试私钥仅在创建期间保存在独立临时目录，退出后不保留在候选中。正式发行密钥由持有者另行管理。

## 安装、回退与恢复

先运行工作台的 Start-Offline.command，确认同样的导入和事务流程。相机已授权连接并匹配 profile 后，用 Start-Camera.command 输入机身八位标识，选择本地能力包和对应 .sig 文件。候选已绑定本批公钥，也支持明确选择的开发者公钥。

“检查回退方案”从该相机自己的已提交事务中恢复所选包前一次状态。首次安装可撤回，卸载也可恢复。界面会先列出回退后的版本和依赖是否满足。其他包及用户设置保留。发生进程中断则先用“恢复中断操作”回到这次操作前状态，等待状态读回再决定是否重试。
