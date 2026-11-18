# Action 5 工作台 · 能力包

需要本机 Node.js 22 和 Python 3。解压本地候选后，运行 workbench/Start-Offline.command。浏览器显示「模拟设备」，安装、卸载、恢复只作用于新建的本地目录。关闭终端会停止工作台。

工作台默认勾选 Foundation 和 a5CLI。点击「检查安装方案」，确认计划后提交安装。照片强化和工程界面使用同批 Optional-capabilities 目录中的归档及对应 .sig 文件导入。两个文件配对，签名与本批本地验收公钥匹配。示例签名密钥仅用于本地验收，本批成品只有公钥。

选择已安装的包，点击「检查卸载方案」可以独立卸载。工程包安装后可启用机身 FactoryMode 和二次下拉调试页。CUBE、媒体及用户设置留在数据目录。中断时用页面上的恢复入口。

真实相机入口以已具备 Root ADB 的受支持机型为前提。在 macOS 上从源码候选运行 workbench/Start.command，传入 --camera 加机身八位标识，并通过 --trust-key 指定独立核对的 Ed25519 公钥。设备端入口与模块映射待实际相机验收。
