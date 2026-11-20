# 启动与 systemd 集成

原厂 unit 文件不改；Foundation 通过新增 unit/drop-in 与 `launch.sh` 接管四个相机服务的启动，同时在每个服务启动前做一次包与固件校验。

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

- drop-in 只做三件事：`Environment="LD_PRELOAD="`、清空原 `ExecStart` 并改为 `launch.sh <role>`、加 `Wants/After=a5-foundation.service`。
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

- `launch.sh` 按 `/run/a5-2x/enabled` 与 feature 文件选择照片/GUI 注入库；关闭时走原厂。
- `boot.py` 失败时拒绝发布扩展状态并让原厂路径继续；不修改原厂 unit 的 Restart 行为来绕过失败。

<!-- CODEX-SUPPLEMENT: 补 boot.py 失败分支、scene/devtools 开关、warm reload 的短时启动上下文和清理条件 -->

## 3. Warm reload

Workbench 更新/回退能力包时需要短时重载 GUI/相机服务。当前实现使用同 boot、PID/start_ticks、nonce 和短时限绑定的临时启动上下文，只在正常空闲、双屏亮时授权，事务完成即撤销；真实 OS 重启会自然清除临时入口。

- 不长期持有防休眠锁，不修改原厂自动关机/AOD。
- 服务重载后 USB 可能休眠；先读设备侧回执再决定是否重试。
- 细节与失败边界由 Codex 复核补充。

## 4. 证据

M6 完整 OS 重启后四包自启、临时适配目录/入口/映射消失；同机连续事务零 QS。限制：单台实验机，不证明所有冷启动/断电场景。

源码：[boot.py](../../foundation/runtime/boot.py) · [launch.sh](../../foundation/runtime/launch.sh) · [warm_reload.py](../../foundation/host/warm_reload.py) · [证据](../EVIDENCE/README.md)
