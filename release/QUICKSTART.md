# 本地候选使用

标准宿主版需要本机 Node.js 22、Python 3.10 及以上和原生 ADB；设备准备（9008/EDL）还需要 `pyusb` 和 `edlclient`。
零依赖便携版 `Action5-Workbench-1.0.0-rc.6-macOS-Portable.zip` / `.dmg` 另附，已内置 Node/Python/adb/libusb/pyusb/edlclient，不需要本机环境。完整源码和对应二进制一起在本批候选提供。请从你已经确认的渠道核对 PUBLIC_KEY_SHA256，再验证 release.json.sig。

解压工作台 ZIP，运行 workbench/Start-Offline.command 可在临时模拟目录体验安装和回退。主机只有默认的 Foundation 与 a5CLI。照片强化和工程界面从独立能力包 ZIP 导入，选择 .tar.gz 和配套 .sig 文件后，先核对确认页的依赖和版本，再提交。

设备准备（原厂/未 Root 相机）：在普通 USB 下点「确认相机」，接入深刷线进入 9008 后点「备份并准备工程模式」；
四件工程材料由用户自备，放在工作台提示的 `Images` 目录，工作台逐项校验 SHA-256，缺失或字节不符会直接拒绝。
准备完成并重启取得 Root ADB 后，再安装能力包；「恢复原厂引导」只使用本机准备会话的备份。

在兼容的已 Root 相机上，运行 workbench/Start-Camera.command 并输入相机 USB 产品名中的八位标识。相机停在正常取景并退出 USB 弹窗，确认两屏唤醒后再安装。安装回执在相机本地执行和保存。rc.6 的正常连续事务无需反复按QS；若异常失联，先查询该次事务回执和当前状态，避免重复提交。主动关机或正常息屏应与安装异常分别判断，不为了取日志强行唤醒正在充电的设备。

勾选包后用“检查回退方案”回到它的上一次状态。可以撤销该包首装、更新或卸载。Foundation 有依赖时需按确认页一起回退，或先处理依赖。若操作进程中断，用“恢复中断操作”读取该次事务日志。

本地候选的四个能力版本已经在实验机验收。正式发布身份与 ABI 组合许可仍在 RIGHTS_REVIEW.md 中登记。
