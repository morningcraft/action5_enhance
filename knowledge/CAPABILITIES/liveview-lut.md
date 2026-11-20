# 实时取景 LUT

> 证据等级：实现细节为源码复核；既有离线/同机结论按EVIDENCE标注，不表示本轮新设备测试。

在相机预览帧的显示副本上应用 LUT/浓度，供后屏/前屏取景；不写录像、照片或原厂 buffer。

## 1. 路径

```
Camera 预览帧
  → liveview_lut/lv_hook.c（显示样本）
  → preview_processor.c（LUT/浓度/颜色处理）
  → Wayland/Weston → 后屏/前屏
GUI 进程 → 菜单、HUD、前屏方向
```

- 只处理相机拥有的显示副本；录像/拍照 buffer 不受影响。
- 前屏镜像/方向由 `front_mirror` 处理；双屏各自保留显示几何。
- 几何与调色是不同职责；当前B路径的ROI/画幅窗口在lv_hook选样本时处理，旧2x另有viewport路径，不能笼统把全部几何归给preview_hook。

## 2. 行为

- 取景与成片使用不同处理调用，但默认共享已发布的LUT选择/浓度。GUI设置与guard成功发布的active值分开，不能看到设置文件就断言显示和成片都已应用。
- 取景 LUT 需要 feature 开启和 `/run/a5-2x/enabled`；关闭时回退原厂显示。
- 显示处理失败时保留原厂帧，不阻塞拍照/录像。
- 历史验收约 30 fps、零错误；双屏计数与 UI 状态不能单独证明颜色，颜色仍需成片对照。

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**源码复核**：照片能力位为A5_FEATURE_LUT、LUT_PREVIEW、LUT_QUICK_SWITCH、ZOOM、CROP、JPEG_RAW（后五项同前缀）。实时LUT/快切依赖照片LUT，PHOTO_VIEW还包括独立zoom/crop显示，因此“关闭取景LUT”不等于关闭整个几何处理。

front_mirror仅处理调用域和qdata标记匹配的自有样本；paired buffer可复用前屏副本，原生REMOTE/RLV保留原NV12。默认编译不启用AB24候选，不应把“clone/paired”全部视为同一个优化已常驻。

source_fps/processed_fps取相邻发布窗口的calls/processed差值；前屏cloned与paired_consumed是不同复用路径，错误及identity/resource降级也要查看。双屏各约30fps不能相加为单路60fps。精确范围及B路径防重复ROI见[取景管线](../PIPELINES/camera-preview.md)。

## 3. 证据与限制

- 同机：双屏取景、LUT 菜单、工程界面开关、约 30 fps（E04）。
- 未覆盖：长录热稳、所有分辨率/帧率组合、跨固件。
- 视频 LUT 的能效/长录目标另记，不因取景 LUT 通过而宣称视频发行可用。

源码：[lv_hook.c](../../capabilities/photo-enhance/liveview_lut/lv_hook.c) · [preview_processor.c](../../capabilities/photo-enhance/liveview_lut/preview_processor.c) · [front_mirror.c](../../capabilities/photo-enhance/liveview_lut/front_mirror/front_mirror.c)
