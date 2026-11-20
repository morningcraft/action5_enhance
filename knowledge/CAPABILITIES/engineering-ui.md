# 机身工程界面

> 本文由 Codex 补充实现细节；未补前以源码与回执为准。
>
<!-- CODEX-OWNED -->

devtools-ui 作为可选包。Foundation 与照片 GUI 共用工程开关入口，默认隐藏 FactoryMode 和工程调试页。

**路径**　Workbench 设置 → 共用 GUI → FactoryMode 及二次下拉

**验收与边界**　FF23 两屏已验开关前后 GUI 代次一致。后屏二次下拉在设置打开且原厂状态就绪时可进入 Debug Page。独立卸载保留照片能力。

[源码](../../capabilities/devtools-ui/engineering_controls.c) · [证据摘要](../EVIDENCE/README.md) · [架构](../ARCHITECTURE.md)
