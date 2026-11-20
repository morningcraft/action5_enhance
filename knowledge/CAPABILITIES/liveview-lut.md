# 实时取景 LUT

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
- 照片 2x/裁切对取景的影响走 `preview_hook.c` 的 viewport 裁切，不是这条 LUT 路径。

## 2. 行为

- 取景 LUT 与照片 LUT 分开：取景可以实时预览，照片 LUT 仍通过拍照 CPU 路径生成最终像素。
- 取景 LUT 需要 feature 开启和 `/run/a5-2x/enabled`；关闭时回退原厂显示。
- 显示处理失败时保留原厂帧，不阻塞拍照/录像。
- 历史验收约 30 fps、零错误；双屏计数与 UI 状态不能单独证明颜色，颜色仍需成片对照。

<!-- CODEX-SUPPLEMENT: 补 front mirror/AB24 缓冲、双屏处理计数口径和实时 LUT 与照片 LUT 的开关关系 -->

## 3. 证据与限制

- 同机：双屏取景、LUT 菜单、工程界面开关、约 30 fps（E04）。
- 未覆盖：长录热稳、所有分辨率/帧率组合、跨固件。
- 视频 LUT 的能效/长录目标另记，不因取景 LUT 通过而宣称视频发行可用。

源码：[lv_hook.c](../../capabilities/photo-enhance/liveview_lut/lv_hook.c) · [preview_processor.c](../../capabilities/photo-enhance/liveview_lut/preview_processor.c) · [front_mirror.c](../../capabilities/photo-enhance/liveview_lut/front_mirror/front_mirror.c)
