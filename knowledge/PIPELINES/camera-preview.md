# 双屏取景管线

取景层与 GUI 层是两个消费者：相机进程输出预览帧，GUI 进程绘制菜单/HUD。扩展只处理相机拥有的显示副本，不修改原厂录像/照片帧。

## 1. 路径

```
Camera 预览帧
 ├─ 原厂视频/照片显示路径
 └─ 扩展显示处理（可选）
      ├─ 2x/裁切：viewport src 裁切（preview_hook）
      └─ LUT：显示副本调色（liveview_lut/lv_hook + preview_processor）
  → Wayland/Weston → 后屏/前屏
GUI 进程 → 菜单、LUT 名称、九宫格、工程界面
```

- **2x 取景**：`preview_hook.c` 拦截相机自有 video surface 的 `wp_viewport` 协议，把 `src` 裁成中央区域；只影响显示，不改 sensor/流配置/目标矩形。
- **实时 LUT**：`liveview_lut/lv_hook.c` 处理显示样本，`preview_processor.c` 做 LUT/浓度/颜色处理；原厂 camera/record buffer 不被写入。
- **前屏镜像**：`liveview_lut/front_mirror/front_mirror.c` 负责前屏方向/镜像处理；信号细节由 Codex 复核。
- **GUI**：LUT 菜单、字体、快切、工程界面在 GUI 进程内注入；与取景帧分开。

## 2. 前置与回退

- 需要 `/run/a5-2x/enabled`、`A5_FEATURE_PHOTO_VIEW`（LUT 预览/2x/裁切）与对应 feature 位。
- 取景处理失败时保留原厂显示样本；不因取景失败阻塞拍照/录像。
- 录像/非照片 surface 不读取照片 zoom 设置；避免视频被照片裁切影响。

## 3. 证据

- 同机验证约 30 fps、零错误；双屏各自处理/镜像计数增加；工程界面开关、LUT 菜单和 HUD 同代次回归（E04）。
- 双屏截图/状态 JSON 只能证明界面或计数，不能单独证明颜色；颜色结论需要成片/像素对照。

<!-- CODEX-SUPPLEMENT: 补 wp_viewport 拦截范围、front mirror/AB24 缓冲、帧计数口径和约 30 fps 的测量方式 -->

源码：[preview_hook.c](../../capabilities/photo-enhance/standalone_2x/preview_hook.c) · [lv_hook.c](../../capabilities/photo-enhance/liveview_lut/lv_hook.c) · [preview_processor.c](../../capabilities/photo-enhance/liveview_lut/preview_processor.c) · [证据](../EVIDENCE/README.md)
