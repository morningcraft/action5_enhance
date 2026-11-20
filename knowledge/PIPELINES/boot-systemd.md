# 启动与扩展事务

systemd管理原厂相机与两个GUI。Foundation验证profile和协议清单后按能力启动模块；SDK工具不参与相机服务启动。正常系统启动归原厂管理。

**冷启动路径**　匹配profile → 校验清单 → 原厂服务就绪 → 按能力加载 → 读回进程、SDK和模块映射。

**安装热重载路径**　普通空闲/双屏前置检查 → 准备短时同boot上下文 → 从systemd核对实际临时启动命令 → 停消费者 → 文件事务 → 新GUI原厂启动查询回执 → 连续8秒电源稳定检查 → 提交 → 撤回临时入口和授权。

原厂GUI可能把热重载误作此前的充电开机，再次熄屏并请求S2。安装器只对后屏GUI的精确启动查询读取应用一次适配，绑定boot、PID/start_ticks、nonce及短时限；前屏保持原厂同步，内核启动节点不改。完整OS重启自然清除临时文件和映射。

**恢复与边界**　中断恢复核对同boot、挂起文件快照和旧nonce，只撤回字节完全匹配的自有旧入口；相机仍健康时重新核对空闲与双屏。已在一个兼容profile上验实际部分消费者中断恢复，不把它当作硬断电/跨固件通用恢复证明。

[运行期源码](../../foundation/runtime/boot.py) · [生命周期](../../foundation/host/camera_lifecycle.py) · [短时上下文](../../foundation/host/warm_reload.py) · [证据摘要](../EVIDENCE/README.md) · [架构](../ARCHITECTURE.md)
