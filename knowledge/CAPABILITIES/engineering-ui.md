# 机身工程界面

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**结论与证据等级**　`源码/离线/同机`：devtools-ui控制原厂工程标签及调试页的可见入口；不授予Root、不改ABL或解锁标志。可独立于照片包装卸，首次没有偏好文件时默认隐藏。

## 1. 共用事件门与可选提供者

Foundation的`liba5_gui_scene.so`和照片包的`liba5_2x_gui.so`复用engineering_gate。每个GUI只选一种主实现，避免两套相同事件门重复加载。

`launch.sh`发现`/run/a5-2x/devtools-ui.enabled`后设置`A5_DEVTOOLS_UI=1`。共用门才会`dlopen`私有包路径`/data/local/a5-2x/devtools-ui/liba5_devtools_gui.so`，读取导出`a5_devtools_controls()`。

提供者是内部`A5EngineeringControls`版本1，回调为enabled/observe/update；这不是未来native slot SDK的公共ABI。库、版本或必要回调不匹配时不启用提供者。

## 2. 开关文件与默认行为

偏好文件为`/data/local/a5-2x/devtools-ui/show-engineering-ui`。只有当前有效用户拥有、普通文件、不可group/world写、恰好两个字节`1`加换行时为开；缺失、链接或内容异常均为关。

Workbench通过设备事务锁检查工程包已安装、没有挂起事务，再原子写`0`或`1`加换行，mode0600。这个开关不是四包manifest字段，也不写原厂全局设置。

卸载工程包只去掉其包载荷，偏好属于用户数据，可能保留；重新安装读取原偏好，不保证每次重装都强制关闭。缺省关闭与保留既有选择分别描述。

## 3. FactoryMode和二次下拉

共用门在原厂GUI槽分发处识别两个原生callback：

| callback | 处理 |
| --- | --- |
| `LiveviewLiveviewPage_onShowFactoryText` | enabled时调用原厂callback；关闭时只隐藏该profile的标签控件 |
| `CameraCtrlCameraCtrlPage_ShowDebugPage` | enabled时放行原生调试页callback；关闭时不打开 |

FactoryMode不是新建的独立应用。控件偏移属于当前profile实现细节，固件变化不能沿用为通用ABI。

`observe()`只记录原生事件中遇到的ArchwayDebugModel对象。显示打开后，`update()`在DeviceTestAdvanced就绪条件下读DebugFlag；若为1，调用原厂onDebugMode并确认达到2，随后标记同步完成。

初始化延迟2.5秒、每秒有限重试、最多120秒；GUI刷新中另外有500ms检查节流。它不是永久重启服务的watchdog，也不会为此创建定时唤醒。若高级模型未就绪，不能仅凭偏好文件存在宣称调试页可用。

## 4. 双屏、热切换与卸载

两个GUI各有自身提供者/模型状态，共享同一偏好文件。偏好开关在正常GUI回调中刷新，可保持GUI代次；不需要为一次显示开关重启相机。

包的安装、升级或卸载仍是消费者停启事务，使用安装器的短时热重载保护。卸载后共用门没有有效提供者，标签/调试入口关闭，照片LUT、2x和独立a5CLI不因此被卸载。

## 5. 证据与限制

- `离线`：原生回调fixture验证开关、提供者和非工程callback透传；包依赖及独立卸载有事务测试。
- `同机`：工程开关前后双GUI代次一致、FactoryMode双屏、后屏二次下拉Debug Page及照片LUT/2x共存已验。M6独立卸载/撤回恢复通过。
- 对照片与工程共用GUI的组合，Foundation需至少0.4.2，照片包需至少0.4.1。不能把工程界面隐藏等同恢复量产固件，或把开关开启等同取得Root。

[提供者源码](../../capabilities/devtools-ui/engineering_controls.c) · [共用门](../../foundation/runtime/engineering_gate.c) · [启动选择](../../foundation/runtime/launch.sh) · [开关事务](../../foundation/host/lifecycle.py)

[离线用例](../../tests/test_devtools.py) · [包生命周期](package-lifecycle.md) · [证据](../EVIDENCE/README.md)
