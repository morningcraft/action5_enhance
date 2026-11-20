# 启动与 systemd 集成

> 证据等级：实现细节为源码复核；既有离线/同机结论按EVIDENCE标注，不表示本轮新设备测试。

原厂 unit 文件不改；Foundation 通过新增 unit/drop-in 与 `launch.sh` 接管四个相机服务的启动，在Foundation oneshot启动时做包与固件校验；不是四个服务各自重复运行boot.py。

## 1. 文件布局

```
/usr/lib/systemd/system/a5-foundation.service             (新增)
/usr/lib/systemd/system/a5-photo-watch.service            (新增)
/usr/lib/systemd/system/dji_camera3.service.d/91-a5-foundation.conf
/usr/lib/systemd/system/qmmf-server.service.d/91-a5-foundation.conf
/usr/lib/systemd/system/gui.service.d/91-a5-foundation.conf
/usr/lib/systemd/system/sub_gui.service.d/91-a5-foundation.conf
/data/local/a5-2x/foundation/launch.sh
/data/local/a5-2x/foundation/boot.py
```

- drop-in的核心字段为：`Environment="LD_PRELOAD="`、清空原 `ExecStart` 并改为 `launch.sh <role>`、加 `Wants/After=a5-foundation.service`；sub_gui另声明Wants=a5-photo-watch.service。
- `a5-foundation.service` 是 oneshot；`a5-photo-watch.service` 运行 `guard.py --boot`，在服务就绪后做健康/目录扫描。
- 所有新增文件由安装事务拥有；卸载/回退只删除自己的文件。

## 2. 启动顺序

```
a5-foundation.service
  → boot.py：校验 active-packages.json、包文件 SHA-256、profile ABI pin、vendor 符号链接
  → 发布 foundation-status.json / 启用共用 GUI 场景库
qmmf-server / dji_camera3 / gui / sub_gui
  → launch.sh 设置 LD_PRELOAD，exec 原厂二进制
a5-photo-watch.service
  → guard.py --boot
```

- `launch.sh` 按/run启用标记选择照片/GUI库；具体feature由库/guard解释；关闭时走原厂。
- `boot.py` 失败时不发布ready，已清标记后launch按实际标记选库；不能由此保证所有启动错误都自动恢复原厂健康；不修改原厂 unit 的 Restart 行为来绕过失败。

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

## 源码复核：标记、失败与热启动

boot.py先清理旧enabled/boot状态/scene/devtools标记，验证active清单mode0600、profile/protocol、manifest拥有者/文件mode/hash、原厂ABI及alias，再发布/run/a5-2x/foundation-status.json。异常输出Foundation inactive，不能把oneshot有PID视为ready。

共用场景启用标记为foundation-scene.enabled；正常验证后所有Foundation组合均发布，a5CLI或photo存在时才创建/验证16字节ui-scene.notify。devtools-ui.enabled表示包存在，不是用户显示偏好；真实开关另见[工程界面](../CAPABILITIES/engineering-ui.md)。照片主GUI库可复用同一场景/工程门，无照片时选择Foundation场景库。

安装器临时99入口必须优先于持久91且由systemctl show确认，再停服务。启动器创建绑定当前boot/新PID/start_ticks/nonce的约20秒lease，适配仅处理后屏原厂boot query的一次精确read；前屏沿用原厂同步。父intent75秒、准备授权180秒；超时与进程不符不获正常热启动映射。

先等原厂延迟查询回执（最多15秒），再做8秒SDK/maps/双屏稳定检查，避免进程刚起来就提交。正常退出撤回入口和intent/lease，映射文件与ack可留tmpfs直到完整OS重启；中断恢复先验证同boot/挂起快照/旧nonce，不能任意覆盖残留入口。 [上下文](../../foundation/host/warm_reload.py) · [临时启动器](../../workbench/runtime/warm_launch.py) · [完整生命周期](../CAPABILITIES/package-lifecycle.md)

## 3. Warm reload

Workbench 更新/回退能力包时需要短时重载 GUI/相机服务。当前实现使用同 boot、PID/start_ticks、nonce 和短时限绑定的临时启动上下文，只在正常空闲、双屏亮时授权，事务完成即撤销；真实 OS 重启会自然清除临时入口。

- 不长期持有防休眠锁，不修改原厂自动关机/AOD。
- 服务重载后 USB 可能休眠；先读设备侧回执再决定是否重试。
- 具体字段/失败范围已在上方及包生命周期页复核，不承诺未知ABI/硬断电通用恢复。

## 4. 证据

M6 完整 OS 重启后四包自启、临时适配目录/入口/映射消失；同机连续事务零 QS。限制：单台实验机，不证明所有冷启动/断电场景。

源码：[boot.py](../../foundation/runtime/boot.py) · [launch.sh](../../foundation/runtime/launch.sh) · [warm_reload.py](../../foundation/host/warm_reload.py) · [证据](../EVIDENCE/README.md)
