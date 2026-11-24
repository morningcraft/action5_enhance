# 0.5.1候选回滚方案（历史） / target.5-6回滚补充

> **2026-11-24 当前回滚边界**：target.5（Foundation0.5.3+三包0.5.2，test-only）已封存；Phase A/影像/重启A/B完成，Workbench安装修复后0.5.3→0.4整组回滚冒烟通过。target.6待Codex生成，仅Workbench USB提示，四包载荷不变。日常相机现为0.4；Phase B未授权。以下0.5.1/rc.1回滚文字为历史；target.5/6回滚仍须整组四包、同一事务、独立验签和原数据/媒体保留。

本方案面向 Workbench 1.1.0-rc.1 / 四包0.5.1。回滚目标为此前M6实机验收的四包：Foundation0.4.2、a5CLI0.4.0、photo-enhance0.4.1、devtools-ui0.4.0。新候选另含 `Action5-rollback-1.1.0-rc.1.zip`、独立签名的 `rollback-plan.json`；不是刷机包，不恢复出厂，不触碰Root ADB、LUT、设置或媒体。

1. 用项目独立公钥验新候选清单/回滚方案。回滚ZIP保留四个旧归档、原始签名、旧公钥和旧release.json/签名；校验旧SPKI指纹、旧release签名、每个旧包及签名摘要、实际manifest的id/version、四包唯一性。旧包不重新签名，不把新公钥当旧包签名人。
2. 在空闲维护边界停止新SDK调用并关闭会话/worker，逐个卸载已登记native能力包。必须先清空native独立账本，才允许降级Foundation。新GUI仅移除自己的页面模型，不修改原厂控件；已加载快照通过服务重建失效。
3. 处理工具依赖。旧 `<0.5.0` 工具不能留在升级后的0.5系统；新tool v1声明0.4.2..<0.6可继续在回滚的0.4.2运行。任何不兼容工具应先卸载，不忽略依赖上界。
4. 用**同一笔四包事务**恢复上述旧组合，不单独把Foundation降到不兼容版本。维护锁、逐文件CAS、只读备份、停止消费者和回读校验沿用原生命周期机制。中断按挂起事务恢复；不在不确定是否提交时盲目重复。
5. 回读四包版本/文件摘要、原厂进程与GUI、Root ADB以及原LUT/设置/媒体。SDK目标启用提示须不存在，不能遗留native worker。未引用公钥和诊断日志可保留审计；私钥不在设备上。

离线演练必须覆盖旧0.4→新0.5.1→安装/卸载示例→按包回退→完整四包降级，以及中断恢复/原数据保持。真实机内回滚、正常开关机/充电、前后屏及拍照仍需另行目标验收；`hardware_validated:false` 会保留在方案中。本次不操作实验机，不把离线fixture当作真机结果。


## Target-test Phase A增补（target.5/6）

target.5（`1.1.0-target.5`，Foundation0.5.3+三包0.5.2）继承M6四包回滚锚点；target.6同四包，仅Workbench USB提示。回滚包以target版本单独命名并由项目身份签署；不覆盖rc.1/target.5。target入口仅在实验机/备份/四包写入范围确认后开放计划页，adapters保持disabled，native/EDL/工程动作禁止。PhaseA回退须整组恢复原M6四包；可用本次迁移事务的整组rollback计划，或独立验签target回滚包。异常先核提交/挂起回执，不把未知事务盲目重做。真实迁移/回退仍由用户后续授权操作者/DSH执行，Codex不代操作设备。
