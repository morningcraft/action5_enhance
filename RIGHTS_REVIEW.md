# 本地候选的分发复核

本轮交付为本地候选，公开发行的独立许可判定仍需完成。各项按可检查的事实登记。

| 项 | 当前事实 | 判定与后续 |
| --- | --- | --- |
| 自有代码与素材 | 逐文件来源列在 RELEASE_ALLOWLIST.csv，完整源码、构建脚本、SDK 与测试归档一起提供 | 自有部分按 GPL-3.0-or-later，文档按 CC BY-SA 4.0 |
| 静态 C runtime | c5_screen_capture 为 ARM64 musl 静态可执行文件 | MIT 为主，保留工具链 COPYRIGHT 全文与 Zig runtime 声明 |
| 原厂／供应商二进制 | 源码与发布归档只记录 profile 指纹，运行时借用目标系统已有组件 | 归档扫描通过，未授予第三方文件的再分发权 |
| 原生 ABI 与 GPL | 自有预加载模块会连接目标私有 ABI／框架 | GPL 的系统库例外及组合范围需逐组件复核，本轮没有新增链接例外 |
| 官方和第三方 LUT | 任何 CUBE 与编译后 LUT 都由使用者准备 | 成品归档排除规则与内容扫描验证 |
| 本地签名 | 四包独立签名，根 manifest 同样签名，持有者可明确指定开发者公钥 | 一次性候选密钥只保留公钥和签名，不作为正式发行身份 |
| 宿主依赖 | Node.js、Python 和 ADB 来自用户本机 | 版本及校验方式记录于 REPRODUCE.md，便携运行期仍可作为后续发行选项 |

GNU 将组合、动态链接及系统库作为需要具体判断的范畴，因此候选报告使用“本地许可清点完成，公开组合许可待复核”。 [GNU GPL FAQ](https://www.gnu.org/licenses/gpl-faq.en.html#GPLIncompatibleLibs) · [GPLv3](https://www.gnu.org/licenses/gpl-3.0.html)
