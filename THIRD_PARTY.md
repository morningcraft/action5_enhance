# 第三方来源和候选分发清单

核对日期为 2026-11-19，目标为 Action 5 Pro 协议 2 本地候选。候选安装包只使用自有源码和实际编译输出。安装器额外包含由自有 warm_bootmode.c 重建的 ARM64 短时启动适配库，其动态链接依赖单独列入 installer-runtime；四个日常相机包沿用已验基线。每件成品和归档内文件由候选中的 release-inventory.json 与 component-inventory.json 记录。

| 项目 | 使用方式 | 候选内容与许可处理 |
| --- | --- | --- |
| Zig 0.16.0 | 外部构建工具 | 编译器自身不进候选。可能进入 ELF 的 Zig runtime builtins 受 MIT 约束，附 third_party/ZIG-LICENSE.txt。 |
| musl | a5CLI 的 c5_screen_capture 静态 C runtime | 随 ELF 静态链接，附工具链实际提供的完整 third_party/MUSL-COPYRIGHT.txt，包含上游列出的各作者与宽松许可。 |
| glibc／libdl／libpthread／libm／ld-linux | 目标系统动态链接接口 | 候选只包含自有 ELF。逐个 DT_NEEDED 记录在组件清单，系统共享库由用户已具备的目标固件提供。 |
| Python 3 和 Node.js 22 | 宿主已安装的解释器 | 使用标准库。解释器及其第三方依赖未捆绑，开发者遵循上游自身的安装和许可说明。 |
| ADB Platform Tools | 外部本地连接工具 | 用户本地准备，候选不复制 Platform Tools。 |
| Playwright 与 Chrome | 只用于开发和验收 | 测试源码允许通过环境变量指定本地安装位置。测试工具自身不进入运行候选。 |
| bkerler/edl、libusb、工程镜像、固件、QNN／QAIRT | 其他历史研究或准备工具 | 候选来源清单未收录这些资产。初始 Root ADB 为本地候选前置条件。 |
| DJI／QTI／Embedded Wizard 私有运行组件 | 原厂 ABI 和动态适配目标 | 只随自有适配源码提供必要声明与固件指纹。无原厂可执行文件、共享库或完整反编译。ABI 适配与 GPL 的组合许可仍列在 RIGHTS_REVIEW.md。 |
| 用户 CUBE、A5LT 与媒体 | 用户自己的运行资料 | 发行源和嵌套归档排除这些内容。 |

本项目自有代码使用 GPL-3.0-or-later，自有文档与图使用 CC BY-SA 4.0。第三方原有声明按原样保留。静态 runtime 的许可全文随每个候选交付。

[musl 上游版权记录](https://git.musl-libc.org/cgit/musl/tree/COPYRIGHT) · [Zig 源码](https://github.com/ziglang/zig) · [LLVM Runtime 工具链说明](https://clang.llvm.org/docs/Toolchain.html) · [GNU 对动态链接与系统库的解释](https://www.gnu.org/licenses/gpl-faq.en.html#SystemLibraryException)


## SD2 native runtime 外部依赖（未打入现有候选）

新增源码通过系统 `libcrypto` 的 EVP API 验证 Ed25519，未复制或捆绑 OpenSSL 源码/二进制。宿主测试使用本机 OpenSSL 3；新Foundation0.5只组入自有策略/转发库；目标系统的libcrypto版本、算法可用性及分发许可仍需在SD4目标环境验收时核对。库/算法不可用时加载器拒绝 native 包。Mac Seatbelt 仅用于本机测试；目标 Linux 使用系统 seccomp/prctl API。此说明不改变 rc.5/rc.6 的冻结依赖清单。
