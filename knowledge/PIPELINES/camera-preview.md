# 双屏取景管线

> 证据等级：实现细节为源码复核；既有离线/同机结论按EVIDENCE标注，不表示本轮新设备测试。

取景层与 GUI 层是两个消费者：相机进程输出预览帧，GUI 进程绘制菜单/HUD。扩展只处理相机拥有的显示副本，不修改原厂录像/照片帧。

## 1. 路径

```
Camera 预览帧
 ├─ 原厂视频/照片显示路径
 └─ 扩展显示处理（可选）
      ├─ 旧2x viewport裁切，或当前自有样本ROI/画幅窗口处理
      └─ LUT：显示副本调色（liveview_lut/lv_hook + preview_processor）
  → Wayland/Weston → 后屏/前屏
GUI 进程 → 菜单、LUT 名称、九宫格、工程界面
```

- **旧2x viewport路径**：`preview_hook.c` 拦截相机自有 video surface 的 `wp_viewport` 协议，把 `src` 裁成中央区域；只影响显示，不改 sensor/流配置/目标矩形。
- **实时 LUT**：`liveview_lut/lv_hook.c` 处理显示样本，`preview_processor.c` 做 LUT/浓度/颜色处理；原厂 camera/record buffer 不被写入。
- **前屏镜像**：`liveview_lut/front_mirror/front_mirror.c` 仅对匹配的自有显示样本做前屏方向补偿/副本复用；信号范围见下方源码复核。
- **GUI**：LUT 菜单、字体、快切、工程界面在 GUI 进程内注入；与取景帧分开。

## 2. 前置与回退

- 需要 `/run/a5-2x/enabled`、`A5_FEATURE_PHOTO_VIEW`（LUT 预览/2x/裁切）与对应 feature 位。
- 取景处理失败时保留原厂显示样本；不因取景失败阻塞拍照/录像。
- 录像/非照片 surface 不读取照片 zoom 设置；避免视频被照片裁切影响。

## 3. 证据

- 同机验证约 30 fps、零错误；双屏各自处理/镜像计数增加；工程界面开关、LUT 菜单和 HUD 同代次回归（E04）。
- 双屏截图/状态 JSON 只能证明界面或计数，不能单独证明颜色；颜色结论需要成片/像素对照。

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

## 4. 源码复核：不能把所有取景几何归到viewport

preview_hook观察当前相机进程wp_viewporter创建的wp_viewport（op1），记录源/目标；在对应wl_surface commit(op6)时改set_source(op1)，不重写destination。源坐标是24.8定点数，仅照片比例族读取zoom，录像不读取照片zoom。

当前带preview-detail标记的B路径在lv_hook中先选自有样本：1x全视野降到640×480，2x直接取中央640×480，新增画幅用a5_photo_preview_window窗口。viewport对已代表ROI的640×480样本跳过再次2x，避免双重裁切。

front_mirror只替换识别到的push-sample调用，须满足调用域/endpoint和自有buffer qdata标记；某前屏调用的原厂对象名是lv_rear_src，不能凭名字推断物理屏。RGBA副本需显示方向补偿；paired-front引用跟随后屏buffer生命周期。REMOTE/RLV端保留原未调色NV12，不能声称手机取景也有机内LUT/ROI。

AB24/pool/paired-front是受编译标记及运行标记控制的候选路径；存在相关源码不等于默认载荷启用。标准build.sh默认不加A5_AB24_SINK_BRIDGE/POOL/DAILY，不能把候选CPU对照数套到所有发行配置。

liveview-status的calls/processed分别计源路径调用/处理成功；source_fps/processed_fps是相邻发布窗口计数差除以elapsed。errors、resource_identity_frames和front_mirror的cloned/paired_consumed/dispatches须一起解释；不能把后屏处理加前屏clone算60fps，也不能只看总次数推导实时帧率。

约30fps和零错误是已跑场景统计，结构/计数不独立证明颜色或显示无冻结，仍需同代次采样及用户实屏。 [窗口实现](../../capabilities/photo-enhance/standalone_2x/photo_geometry.h) · [镜像范围](../../capabilities/photo-enhance/liveview_lut/front_mirror/front_mirror.c)

源码：[preview_hook.c](../../capabilities/photo-enhance/standalone_2x/preview_hook.c) · [lv_hook.c](../../capabilities/photo-enhance/liveview_lut/lv_hook.c) · [preview_processor.c](../../capabilities/photo-enhance/liveview_lut/preview_processor.c) · [证据](../EVIDENCE/README.md)
