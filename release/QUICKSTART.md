# 本地候选使用

请先准备本机 Node.js 22、Python 3.10 及以上和原生 ADB。完整源码和对应二进制一起在本批候选提供。请从你已经确认的渠道核对 PUBLIC_KEY_SHA256，再验证 release.json.sig。

解压工作台 ZIP，运行 workbench/Start-Offline.command 可在临时模拟目录体验安装和回退。主机只有默认的 Foundation 与 a5CLI。照片强化和工程界面从独立能力包 ZIP 导入，选择 .tar.gz 和配套 .sig 文件后，先核对确认页的依赖和版本，再提交。

在兼容的已 Root 相机上，运行 workbench/Start-Camera.command 并输入相机 USB 产品名中的八位标识。相机停在正常取景并退出 USB 弹窗，确认两屏唤醒后再安装。安装回执在相机本地执行和保存，USB 暂时消失时先唤醒并查询当前状态。

勾选包后用“检查回退方案”回到它的上一次状态。可以撤销该包首装、更新或卸载。Foundation 有依赖时需按确认页一起回退，或先处理依赖。若操作进程中断，用“恢复中断操作”读取该次事务日志。

本地候选的四个能力版本已经在实验机验收。正式发布身份与 ABI 组合许可仍在 RIGHTS_REVIEW.md 中登记。
