# Action 5 Enhance 本地候选

本地候选 Workbench 1.0.0-rc.6 面向已具备 Root ADB 的受支持 Action 5 Pro，host 为 macOS。四包基线为 Foundation 0.4.2、a5CLI 0.4.0、photo-enhance 0.4.1 和 devtools-ui 0.4.0，安装载荷与实机验收版本逐字节比对。

- Action5-Workbench-1.0.0-rc.6-macOS.zip 内置 Foundation 与 a5CLI（标准宿主版，需要本机 Node/Python/ADB）。
- Action5-Workbench-1.0.0-rc.6-macOS-Portable.zip / .dmg 为零依赖便携版（另附），内置 Node/Python/adb/libusb/pyusb/edlclient。
- Optional-capabilities-1.0.0-rc.6.zip 提供照片包与工程包，归档和签名单独配对。
- action5-enhance-source-1.0.0-rc.6.zip 是这批候选的完整自有源码、构建工具、测试、知识库与 SDK。
- release.json 和 release.json.sig 关联全部工件，release-public.pem 是这批本地候选公钥。SHA256SUMS 与签名配合用于独立核验。
- macOS.dmg 包含同一工作台 App 和使用说明，运行依赖来自用户本机。

先读取 REPRODUCE.md 和 THIRD_PARTY.md。候选使用本地临时签名身份。公开发行另需完成 RIGHTS_REVIEW.md 中的 ABI 组合许可与正式发布身份确认。源码、二进制和依赖记录跟随同一候选交付。
