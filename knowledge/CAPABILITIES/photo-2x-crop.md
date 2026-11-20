# 2x 与新增画幅

在 JPEG 输出路径上做中央逐像素裁切；DNG 仍保持全幅。不是数码变焦/插值，也不是无损 2x 传感器模式。

## 1. 几何

原图 7296×5472（L 4:3）：

| 模式 | 输出 | 窗口 |
| --- | --- | --- |
| 1x 全幅 | 7296×5472 | 0,0,7296,5472 |
| 2x | 3648×2736 | 1824,1368,3648,2736 |
| 1:1 | 5472×5472 | 912,0,5472,5472 |
| 2.39:1 | 7296×3052 | 0,1210,7296,3052 |

- 2x 是中央裁切，不插值；细节来自全幅原图。
- 1:1/2.39:1 只改 JPEG 输出和取景窗口；DNG 全幅。
- 新增画幅只允许从原厂 L(4:3) 单拍选择；其他规格/模式组合各自验收，不外推。

## 2. 前置与回退

- `A5_FEATURE_CROP` 开启；
- `/run/a5-2x/photo-crop.supported` 必须为 `2`；
- 当前拍照条件（单拍/格式/尺寸）匹配；不匹配时回退原厂全幅。
- 取景裁切由 `preview_hook.c` 在显示 surface 的 viewport 层完成，不改 sensor mode/流配置。

## 3. 证据

- 同机：1x/2x/1:1/2.39:1 JPEG 全解码、尺寸/ROI 正确、双屏 zoom 一致（E09）。
- 未验：其他画幅/分辨率/连拍/RAW 单独裁切。
- 历史判据强调“不能只凭返回码或输出尺寸证明 2x”，必须结合中央 ROI 代码与实际出片。

源码：[photo_geometry.h](../../capabilities/photo-enhance/standalone_2x/photo_geometry.h) · [roi_copy.c](../../capabilities/photo-enhance/standalone_2x/roi_copy.c) · [preview_hook.c](../../capabilities/photo-enhance/standalone_2x/preview_hook.c)
