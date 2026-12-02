# 机器诊断与 a5CLI

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**结论与证据等级**　`源码`：a5CLI是按需执行的Shell/Python工具，不是常驻Agent，也不提供权限沙箱。`离线/同机`：已验路径见E03/E04/E06/E08；存在命令不等于该命令已在本次真机验收。

## 1. 安装与调用

主入口为`/data/local/a5-2x/a5CLI/a5CLI`。`/data/local/a5-2x/c5`、`bin/a5cli`、`bin/c5`是包内脚本别名；源码仍有`c5_`文件名，不代表另一份运行实现。Shell入口由自身位置寻找相邻Python文件，不依赖开发者电脑目录。

Foundation先校验已装文件并准备共用场景库；只有a5CLI且无照片包时，也能采集双屏结构。没有照片扩展时，照片专属状态可以缺失，不能把所有空字段都判成设备异常。

## 2. 实际命令与副作用

| 命令 | 实现/结果 | 边界 |
| --- | --- | --- |
| `help` / `info` | 帮助/聚合摘要 | info仅抽取get_status的部分字段 |
| `get_status` | 系统、存储、电池、温区、网络与服务JSON | 只读，但可能含UUID、MAC、SSID；缺值部分会回落0，不等于测得0，不原样公开 |
| `cam_status` | systemd服务及模式摘要 | 不触发拍摄，不证明图像正在更新 |
| `log <module> [n]` | 列最近日志文件 | 是文件列表，不是安全脱敏后的日志正文 |
| `diagnostics` | `a5-c5-diagnostics/v1` | 有界状态白名单、可用性/错误与安装一致性摘要；不是主观画质验收 |
| `sample <1-60>` | 短时CPU/温区/供电/帧计数采样 | `seconds+1`个时间点；供电遥测不是校准整机功耗仪 |
| `ui-scene` | 一次双屏结构采集 | 有token、进程代次及时间窗；可返回complete/partial/timeout，不是实时视频流 |
| `touch <rear/front> ...` | tap/long-press/swipe输入注入 | 有写副作用，可能改变模式/设置；只能在明确授权场景使用 |
| `record start/stop` | 普通Video录制启停与媒体回执 | 不替用户选择模式；必须先是普通视频profile1 |
| `power-off [--check]` | 空闲检查/正常Linux关机 | 真实执行会断开连接；不是关屏、QS模拟或EDL准备 |
| `set_charge 0/1` | 写充电禁止节点，0允许/1禁止 | 真实改变充电策略；本次充电实屏验收没有调用它，不用于掩盖充电问题 |

`screenview`和`capture`不是当前Shell入口的命令；未知命令会回落help，因此不能把退出0当作操作成功。主机截图工具为`c5_screen.py`，使用机内`c5_screen_capture`；按需屏幕/图层取证与ui-scene结构采样分开。截图可能包含个人画面，不能因工具只读就视为可公开。

## 3. 诊断如何判断新鲜

`c5_ui_scene.py`要求Root及受支持的USB状态，识别两个GUI的PID/start_ticks；清点通知文件及回执命名空间后发起本次token请求。返回必须匹配token、display、当前进程代次和采集时间窗，旧进程/旧回执不被算成本次成功。

`complete`表示两屏结构均被观察到；其菜单、对话框、布局和字体字段仍需逐项解释。AOD/关机页面不等于liveview；结构完整、截图可解码、计数递增和用户看见真实取景是不同证据。

`diagnostics`优先读取有界运行事实，避免直接附带身份和原日志；`get_status`为较早的完整聚合工具，隐私边界不同。分享诊断前仍应核对内容。

## 4. 录制与关机保护

`record`先要求USB Root、无探针录制、服务代次稳定、普通视频格式和可写存储。start不仅检查返回码，还等待原厂录制状态及正在写入的MP4；stop等待idle与writer关闭，再核对已关闭媒体。不得用snapshot API代替普通录制。

`power-off --check`只核对普通photo5/capture0或video1/record3、无维护/挂起job、无媒体writer。默认真实关机会安排一次两秒后的提交任务，提交时再次检查；这不是周期唤醒功能。本轮M6的正常关开机是机身按键验收，不能据此声称CLI关机入口已重新实测。

## 5. 验证与限制

- `离线`：camera-control/touch/power/diagnostics单元测试验证参数、状态门和拒绝路径，未连相机执行写命令。
- `同机`：默认组合双屏诊断、工程开关同代次及M6预览/保留状态有回执；不把M6扩大成每条CLI写命令全测。
- 用户授权由操作者判断；“Root能执行”和“可在当前任务执行”不是同一件事。严禁开机状态下尝试snapshot拍照/录制。

[命令分发源码](../../capabilities/a5CLI/a5CLI) · [诊断](../../capabilities/a5CLI/c5_diagnostics.py) · [双屏结构](../../capabilities/a5CLI/c5_ui_scene.py) · [截图](../../capabilities/a5CLI/c5_screen.py)

[录制保护](../../capabilities/a5CLI/c5_camera_control.py) · [关机保护](../../capabilities/a5CLI/c5_power.py) · [触控](../../capabilities/a5CLI/c5_touch.py) · [离线用例](../../capabilities/a5CLI/test_c5_camera_control.py) · [证据](../EVIDENCE/README.md)
