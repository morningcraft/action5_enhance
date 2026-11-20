# 四包生命周期与热重载

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**结论与证据等级**　`源码/离线/同机`：本页描述协议2四包的已实现生命周期。rc.5完成单台兼容设备验收；rc.6的新增设备准备和便携包装只有离线证据，不能沿用为EDL实机通过。

## 1. 包与启用清单

包内manifest实际字段为`schema/channel/id/kind/version/protocol/profile/requires/files`。schema2、protocol2、已登记profile；每个files条目包含相对根路径、mode和SHA-256。四包文件布局是安装器闭集白名单，不能靠自报manifest扩大写入权限。

`/data/local/a5-2x/active-packages.json`为mode0600：顶层只有protocol、profile、packages；packages以包id为键保存完整manifest。它不是feature设置或SDK工具注册表。

| 已验包 | 版本 | Foundation依赖 |
| --- | --- | --- |
| foundation | 0.4.2 | 无 |
| a5CLI | 0.4.0 | >=0.4.0,<0.5.0 |
| photo-enhance | 0.4.1 | >=0.4.1,<0.5.0 |
| devtools-ui | 0.4.0 | >=0.4.2,<0.5.0 |

能力包无强制相互安装依赖；照片/工程共存还核对GUI兼容版本。默认F+a5CLI，卸载Foundation必须同时解决所有依赖。错误签名/profile/依赖在写受管安装载荷前拒绝（独立stage上传与安装载荷写入不是同一步）。

## 2. scope与提交顺序

事务scope是`Transaction.allowed`路径集合，不是manifest里的新scope字段：四包适配器以已登记LAYOUTS文件并集及启用清单构造；SDK工具另用自身命名空间。路径逐级拒绝符号链接、越界及拥有者异常。

1. 校验归档、签名、依赖和当前版本/文件pin，建立before/after状态。
2. 将每个旧/新文件快照和pin写到pending journal，state.json记录schema、root、phase、files；files项为name/before/after，pin包含mode与摘要或null。
3. 在正常idle、双屏活跃且无弹窗时准备临时启动入口；核对systemd实际ExecStart后才停消费者。
4. CAS验证当前文件仍属于before/after允许值，逐文件原子替换、fsync及读回；更新启用清单与载荷在同一事务内。
5. 重启并核对SDK、进程代次、实际加载inode、包就绪状态及电源稳定，随后committed。
6. 完成记录归档为committed-*；失败回滚记录另存，不能将“回滚文件成功”当作“服务已恢复成功”。

这不是全目录瞬时原子切换：通过消费者静止、逐文件原子写及持久journal达成可回退。用户CUBE、媒体、设置/目录不属于被任意清空的安装载荷。

## 3. 按包回退不是整机快照

rollback-plan从最新匹配的committed记录查所选包前一次manifest，校验状态快照及每个before文件摘要。未参与本次选择的已装包保留；重组整体清单后再检查依赖和文件唯一归属。

首次安装回退可删除该包，卸载回退可恢复该包。同版本重装不必产生新的版本目标；当前版本/历史快照改变会拒绝过期计划。Foundation有依赖时不能独自回退到不满足条件的版本。

## 4. warm reload凭据

| 对象 | 生效范围 |
| --- | --- |
| `/run/a5-warm-reload/<nonce>/intent.json` | boot、token、expires_ns；启动意图75秒 |
| 启动器创建的GUI lease | 新PID、start_ticks、display、boot、token，约20秒 |
| `99-a5-warm-reload.conf` | 仅后屏GUI的临时ExecStart；优先于持久91配置，必须读回实际入口 |
| `gui-0.ack` | 该代GUI的PID/start_ticks、原始和有效启动模式 |

适配库只在精确原厂boot query调用域、精确内核节点的首次read上，将已授权的充电模式1/8视为正常0；不写内核节点、不改原厂二进制。前屏沿用原厂状态同步。其他调用/模式、无效凭据及真实冷启动保留原值。

SDK/maps先就绪不等于原厂延迟启动查询已运行：安装器先有界等待回执，再检查8秒稳定窗口。授权准备本身有180秒上限，不是永久热启动许可。

## 5. 中断恢复和清理

warm-context.json绑定原boot、pending文件快照摘要和旧nonce。显式recover在相机健康时重新检查idle/双屏；消费者不完整时必须有匹配的同boot事务凭据，并拒绝忙碌或含混代次。

旧99入口只有与该nonce的预期字节完全相等才撤回；不覆盖其他操作者配置。恢复使用同一文件journal，原进程仍持锁时不能由第二个进程并行修改。

正常退出撤回临时入口、intent和lease；小型映射文件/回执可留tmpfs，真实OS重启自然清除。过期启动器走原厂环境，不是常驻wake lock。突发断电、未知符号或原厂服务故障不由“多数失败回原样”推定为绝对可恢复。

## 6. 回执与证据边界

主机以目标产品/USB拓扑匹配Root ADB；每次请求上传独立stage并验证摘要，由设备systemd任务执行，RuntimeMaxSec180秒，回执在设备保存。USB中断时先查询该次状态，不盲目重新提交。

`离线`：路径/版本/依赖、写入中断、健康失败、回退快照篡改和热启动约束均有用例。`同机`：E08覆盖8项最终事务及部分消费者中断恢复；是同内容准备事务加停止后屏，未做硬断电测试。完整OS重启证实临时适配退出，日常四包保留。

[包格式](../../foundation/host/packages.py) · [文件事务](../../foundation/host/file_transaction.py) · [生命周期](../../foundation/host/lifecycle.py) · [相机适配](../../foundation/host/camera_lifecycle.py)

[热重载](../../foundation/host/warm_reload.py) · [启动器](../../workbench/runtime/warm_launch.py) · [设备执行](../../foundation/host/workbench_device.py) · [回退测试](../../tests/test_package_rollback.py) · [证据](../EVIDENCE/README.md)
