# 系统与包架构

受支持 profile 的系统使用 ARM64、Linux 5.15.123-ab602 和 systemd。相机处理涉及 QMMF、Camera 与两块 GUI。Foundation 按已校验的包合约组织启动，Workbench 负责宿主侧计划和事务。SDK 工具由用户明确调用。

![Action 5 Pro 包与运行路径](assets/topology.svg)

```mermaid
flowchart LR
    Host[Workbench] --> Verify[校验归档与设备 profile]
    Verify --> Tx[写入拥有的文件并回读]
    Tx --> Foundation[Foundation]
    Foundation --> Photo[photo-enhance]
    Foundation --> Devtools[devtools-ui]
    Foundation --> CLI[a5CLI]
    SDK[a5ext 显式运行 SDK 工具] --> Health[读取 Foundation 已发布状态]
    Foundation --> Health
```

| 日常基线 | 版本 | 运行职责 |
| --- | --- | --- |
| Foundation | 0.4.2 | 校验、启动分发、事务及共用 GUI |
| a5CLI | 0.4.0 | 设备状态、双屏诊断、现场截图及已确认的相机控制 |
| photo-enhance | 0.4.1 | CPU 照片 LUT、双屏取景、2x、裁切与 JPEG+RAW |
| devtools-ui | 0.4.0 | 可选 FactoryMode 和调试页 |

目标适配层在替换服务消费者之前先检查可重载状态，再校验新进程映射和 SDK 就绪。崩溃或未提交事务走文件回读与恢复流程。SDK 工具的安装状态存于独立目录，沿用文件事务但不改变四包清单和相机服务的启动配置。

同机实测包括首次安装、冷启、Workbench 依赖升级、按包撤回和照片回归。布置与验证入口见 [Foundation 启动校验](../foundation/runtime/boot.py)、[启动分发](../foundation/runtime/launch.sh)、[文件事务](../foundation/host/file_transaction.py) 与 [脱敏验收](EVIDENCE/README.md)。
