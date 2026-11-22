# 脱敏验收索引

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**等级**　`源码`可直接检视实现；`离线`是在fixture/虚拟协议或本地归档验证；`同机`限定一个已授权兼容profile实验样本；`跨机`没有在此确认。本页提供脱敏摘要和可分发源码/测试链接，原始机身身份、图片/日志及私人备份不进入知识库。

## 1. 日期和版本不能混用

最后设备证据仍是2026-11-19，不声称11月20日重新读过设备。四包基线为Foundation0.4.2、a5CLI0.4.0、photo-enhance0.4.1、devtools-ui0.4.0。

rc.5是11月19日安装生命周期实机基线。11月20日rc.6新增EDL准备/页面与便携包装，只有源码和离线验证；native slot SDK已有SD1–SD4离线源码/安装与适配模型闭环，尚未部署真机。Git已提交或候选可启动，不会自动提升为真机证据。

## 2. E01–E10：保留已有证据范围

| 编号/等级 | 已核对的场景与边界 | 源码/可复现用例 |
| --- | --- | --- |
| E01 Foundation，离线＋同机 | 已Root原厂管线起点、默认双包首装、OS重启、双屏诊断、普通照片和卸载 | [boot](../../foundation/runtime/boot.py)、[适配层](../../foundation/host/camera_lifecycle.py)、[用例](../../tests/test_camera_lifecycle.py) |
| E02 照片包，同机 | 空目录、用户CUBE、像素开关对照、1x/2x/两种裁切、JPEG+RAW、独立卸载及历史相册回看；不泛化Burst | [返回路径](../../capabilities/photo-enhance/standalone_2x/jpeg_return.c)、[照片包用例](../../tests/test_photo_package.py) |
| E03 Workbench，离线＋同机 | 正确签名导入、依赖升级、工程开关和恢复；错误签名/协议负向项为离线 | [桥接](../../workbench/package_bridge.py)、[用例](../../tests/test_workbench_bridge.py) |
| E04 预览回归，同机 | 工程开关同GUI代次、双屏约30fps零错、JPEG全解码及所选LUT元数据；计数不独立证明颜色 | [预览实现](../../capabilities/photo-enhance/liveview_lut/lv_hook.c)、[工程门](../../foundation/runtime/engineering_gate.c) |
| E05 M3资源，同机 | 50份LUT摘要和190个当时既有媒体条目的路径/大小/mtime一致，是当轮样本 | [资源保留用例](../../tests/test_devtools.py) |
| E06 SDK，离线＋同机 | example-health安装、显式运行ready=true、卸载，日常四包/服务代次及50LUT/192媒体保持 | [SDK](../../foundation/sdk/README.md)、[用例](../../tests/test_sdk.py) |
| E07 rc.5候选，离线 | 66项历史本地测试，源码复建、成品浏览器、签名/递归资源检查；不是第三方组合许可结论 | [构建](../../tools/build-candidate.py)、[核验](../../tools/verify-candidate.py)、[审计用例](../../tests/test_release_audit.py) |
| E08 M6生命周期，同机 | 最终8项事务及实际部分消费者中断恢复，连续零QS；完整OS重启清除临时适配；未做硬断电故障注入 | [生命周期](../../foundation/host/lifecycle.py)、[热重载](../../foundation/host/warm_reload.py)、[用例](../../tests/test_warm_reload.py) |
| E09 M6照片/数据，同机 | 1x7296×5472、2x3648×2736、完整解码/元数据/双屏zoom，50LUT和192原媒体保留，仅3张测试JPEG新增；派生目录stat缓存重建，逻辑一致 | [几何](../../capabilities/photo-enhance/standalone_2x/photo_geometry.h)、[元数据](../../capabilities/photo-enhance/standalone_2x/photo_lut_metadata.c) |
| E10 正常电源，同机＋用户实屏 | 关开机双屏恢复；91%关机后接线显示充电动画/电量；满电黑屏单一原因未证、未测完整充电曲线 | [电源范围](../PIPELINES/power-thermal.md)、[保护检查](../../foundation/host/device_services.py) |

上表同机行是既有操作者回执的匿名摘要，所链源码/单元测试供阅读和离线复现，**不充当公开原始真机日志**。M6最后同版本重装与此前实际跨版本往返也分开记录，不将前者冒充版本升级证据。

## 3. E11–E13：rc.6新增边界

| 编号/等级 | 已有结果 | 没有验证的内容/源码 |
| --- | --- | --- |
| E11 EDL，源码＋离线 | 既有记录147项虚拟Firehose/GPT/材料/备份/回滚/桥接测试 | rc.6没有真实9008 unlock/restore；[准备实现](../../foundation/prep/README.md)、[虚拟会话](../../tests/test_prep_edl.py)、[恢复用例](../../tests/test_prep_restore.py) |
| E12 Portable，源码＋离线 | 内置运行时构建、sanitized PATH及fixture/依赖探测冒烟；既有rc.6记录206项总测试含环境相关项 | 不等于实机EDL/跨平台通过；[构建器](../../tools/build-portable.py)、[条件化集成测试](../../tests/test_portable_build.py) |
| E13 Native SDK，源码/离线 | SD1/SD2运行时；SD3四包0.5、独立账本/信任锚/事务/Workbench离线闭环 | SD4离线新增边界适配、GUI模型与preview-marker；日常未升级、真实入口仍关闭，目标GUI/管线/性能待验。[运行时合同](../../foundation/sdk/NATIVE_RUNTIME.md)、[测试](../../tests/test_native_runtime.py) |

初始Root的历史母项目操作者实验，不等于rc.6新的准备后端已在设备复验。标准macOS与arm64便携包装、当前profile与其他固件也不互相外推。

## 4. 本轮文档复核

本轮以源码核对命令、字段、依赖、调用作用域及失败分支；运行本地链接/脱敏/SVG检查和离线测试，不连接设备、不重建候选。具体本轮测试数量及有条件跳过项在[扩写交接](../EXPANSION_PLAN.md)记录；不能用历史206项替代本次实际执行数量。

[架构](../ARCHITECTURE.md) · [包生命周期](../CAPABILITIES/package-lifecycle.md) · [工具SDK](../CAPABILITIES/sdk-tools.md) · [安全边界](../SAFETY.md)
