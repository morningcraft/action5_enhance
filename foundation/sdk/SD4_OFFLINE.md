# SD4 离线适配器与页面模型

本次源码构建四包0.5.1，Workbench目标1.1.0-rc.1；保留SD3的0.5.0布局与旧0.4归档兼容。目标硬件尚未验收，`native-adapters.json` 固定为 `enabled:false / offline-only`，boot拒绝未验策略并清除旧启用提示。正式包签名不解除此限制。

## 真实边界与回退

[Foundation适配器](../runtime/capability_adapters.c) 的 [接口](include/a5_adapters.h) 区分 display-copy、recorder、photo-return、状态和display0/1。只有 LIVE 的前/后屏自有显示副本进入preview；不改原厂输入或录像/照片buffer。暂只接受紧密RGBA/NV12，未知布局/别名/错误状态直接原指针回退。有效no-op保留原数据，不算处理错误。

[photo桥](../../capabilities/photo-enhance/standalone_2x/sdk_bridge.c) 已接在现有camera JPEG返回与LV新建RGBA显示副本边界，仍默认关闭。控制面预开会话/分配scratch，帧内不加载库、不重连、不轮询开关。`a5_sdk_control_rebind/detach` 是受信生命周期入口：服务重建后须在控制路径重新绑定；禁止在帧回调里补连，也未新增定时唤醒/信号hook。

DJI照片buffer是24B offset表+主图/缩略图/屏幕图，不是单张JPEG。桥先验证三图封装，拒绝会导致丢失side metadata的gap/trailer；处理三张独立JPEG后原子重建，尺寸不变、metadata复制flags7，结果随原sample的weak-ref释放。任一图失败或超限回退整个输入包。80ms单调时钟共享deadline覆盖extract/parse/三次调用/build/copy/metadata/weak阶段；不接受迟到结果。可信GStreamer调用或OS调度不能被安全强制中断，因此不宣称整条回调硬实时≤80ms。真实JPEG解码/画质、JPEG+RAW同步和目标机预算仍待验。

`photo-geometry`只返回源图内矩形，不写传感器/流设置。[a5CLI命令桥](../runtime/capability_command.py)显式按package和command路由JSON stdin，不混入其他包、不提供任意shell。真实根目录仍按disabled策略拒绝SDK命令；本机fixture命令可以离线验证。

## GUI模型扩展

旧 `a5-capability-sdk/v1` ABI1结构不变。新能力包以 `sdk.gui_model:"a5-gui-model/v1"` 协商 [可选导出](include/a5_gui_model.h)，依赖Foundation>=0.5.1；未声明的export拒绝，旧gui-register仍兼容NULL opaque。`a5ext new NAME --slot gui-page`生成最小自有标签页模型。

`a5_slot_gui_model(request_json, output_json, capacity, error, error_size)` 只交换数据；初始化100ms、事件20ms。页面最多4、单页16控件/总32，JSON≤16KiB。模型字段严格为schema/pages及页面id/title/controls；控件是label/toggle/button，不能含原厂对象、文件入口、函数指针或额外属性。

[GuiPageBridge](../runtime/capability_gui.py)绑定已批准包的归档SHA，赋予`sdk/<包>/<页面>/<控件>`对象ID。事件必须携带当前revision和generation；旧版本、重挂载、跨包、禁用控件、标签回调均拒绝。模型先全量校验再原子提交，失败/熔断/卸载只清自己的模型。C客户端错误/超时会回退，调用方须刷新模型后再发事件，不能盲目重放。已完成模型桥与C/worker往返；**未把新页渲染接入原厂GUI工具包**，没有冒充真机页面已显示。

## preview-marker基础

[example-preview-marker](../../examples/example-preview-marker/README.md)是单独签名能力包，只在RGBA显示副本左上角画2×2 cyan；不含拍照或录像hook。宿主单元与真实worker/C适配器往返验证源数据、其他像素和非显示角色保持；不能据此声称真机角标位置/方向/帧率已验。未知/不支持输入回退，卸载/重建运行时后不再调用。

构建从干净项目目录或候选源码快照执行：

```sh
tools/a5ext build examples/example-preview-marker --zig /path/to/zig
tools/a5ext pack examples/example-preview-marker --output /new-dir/sdk-example-preview-marker-0.1.0.tar.gz
```

候选中提供ARM64示例归档与项目正式签名。macOS离线执行使用同一源码的宿主fixture构建和独立临时测试签名；不会把宿主库装进目标Foundation或用长期发行私钥签篡改测试。

## 后续目标验收门

Linux worker/seccomp/libcrypto、真实renderer/生产者就绪、会话重绑定/卸载、前后屏角标、普通拍照/LUT/2x/RAW/录像、正常开关机/充电及功耗预算均保留目标验证。未操作实验机，不发布。新候选默认进入离线预览，真实相机启动入口关闭；后续启用须另有目标验收和新批准策略。
