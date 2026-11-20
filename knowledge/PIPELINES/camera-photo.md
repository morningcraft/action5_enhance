# 照片处理管线

适用普通拍照路径（非录像、非相册编辑）。当前能力：L(4:3) 的 LUT、2x、1:1、2.39:1，以及 JPEG+RAW（DNG 全幅）。所有结果都通过原厂保存/相册链路落盘；扩展不直接写媒体数据库。

## 1. 用户可见路径

```
拍照按键
  → 原厂 Camera/QMMF 生成 JPEG（硬件 JPEG 节点）
  → 扩展在返回路径替换/保留 JPEG
  → 原厂 JPEG/DNG writer 保存
  → 原厂相册索引（AC004.db）
```

- **不套 LUT、不裁切、不 2x**：`jpeg_return` 直接返回原厂 buffer。
- **套 LUT/2x/裁切**：扩展用本机 NV12 帧重新生成 JPEG（主图+缩略图+回看图），替换返回 buffer；原厂 writer 事务照常提交。
- **JPEG+RAW**：JPEG 按上述处理，DNG 仍由原厂生成全幅 CFA；扩展只修正 DNG 内嵌预览的声明尺寸。

## 2. 任务产生：qmmf-server 侧只读观察

`native_jpeg_probe.c` 注入 `qmmf-server`：

- 在原厂 JPEG 节点上用**进程内存内**的虚表替换做只读观察（不改原厂 buffer/格式/请求，服务重启后自动消失）。
- 读取本次拍摄的格式/尺寸，复制一份 NV12 帧到自有路径。
- 写 `/run/a5-2x/pending.job`：`magic/version/token/frame/zoom/reserved/lut_id/lut_strength/format/raw`。
- 仅在普通拍照条件匹配、feature 位允许、任务未被消费时写 job；异常时由 camera 侧回退原厂。

<!-- CODEX-SUPPLEMENT: 补四个虚表槽/请求字段、job 写入时机、格式码与 A5Job 各字段的准确含义 -->

## 3. 返回路径：dji_camera3 侧替换 JPEG

### 3.1 调用点

`camera_hook.c` 拦截 `gst_sample_get_buffer`：

- 只在 `libgst_frwk_base` 的已验收调用点范围内生效（不是全局 hook）。
- 调用 `a5_jpeg_return(sample, original_buffer)`；失败时返回 original。

`jpeg_return.c` 的执行顺序：

1. 检查 `A5_FEATURE_JPEG`（= LUT \| 2x \| 裁切）与 `/run/a5-2x/enabled`；
2. 检查 sample 为 `image/jpeg`、尺寸等于预期输入；
3. 读取 pending job；检查 job 合法、消费锁（`consumer.lock`）不重叠；
4. 备份原厂 JPEG（`.stock.jpg`）；
5. 在 4 秒 deadline 内调用 `encode_frame.py`（独立子进程，不加载 DJI 预加载库）生成 `.return.jpg`；
6. `packet_buffer` 把新主图/缩略图/回看图装回原厂 JPEG 容器结构；
7. 用 weak-ref 释放临时 buffer。

任何一步失败都返回原厂 sample，并重置临时状态；不会把半截结果交给 writer。

### 3.2 CPU 编码子进程

`encode_frame.py`：

- 输入：own NV12 帧（全幅或中央 ROI）、几何参数；
- 需要 LUT 时加载 `libphoto_lut.so`，调用 `a5_photo_lut_nv12_file`（CPU 3D LUT + 浓度混合）；
- 需要 2x/裁切时按 `photo_geometry.h` 的窗口裁切；
- 加载 `liba5_2x_camera.so` 的 `a5_photo_yuv_encode_*` 生成主图、thumb、screen 三份 JPEG；
- 输出状态文件，供 camera 侧判断成功/失败。

### 3.3 元数据

- `metadata_hook.c`：在 JPEG writer 调用上下文内按 token 匹配本次 writer，修正尺寸/摘要；
- `photo_lut_metadata.c`：写入实际 LUT 名称、浓度等 EXIF/XMP 信息；
- `dng_preview_metadata.c`：JPEG+RAW 时修正 DNG 内嵌缩略图/回看图的 SOF 声明尺寸；不重写 RAW CFA。

<!-- CODEX-SUPPLEMENT: 补 packet_buffer 的 JPEG 容器结构、EXIF/XMP 具体字段、DNG IFD 修正点和 writer ABI 校验 -->

## 4. 几何

`photo_geometry.h` 的实测窗口（原图 7296×5472）：

| 模式 | 窗口 (x,y,w,h) | 输出 JPEG | 预览缩略/回看 |
| --- | --- | --- | --- |
| 1x 全幅 | 0,0,7296,5472 | 7296×5472 | 160×120 / 960×720 |
| 2x | 1824,1368,3648,2736 | 3648×2736 | 160×120 / 960×720 |
| 1:1 | 912,0,5472,5472 | 5472×5472 | 160×160 / 720×720 |
| 2.39:1 | 0,1210,7296,3052 | 7296×3052 | 158×66 / 960×402 |

- 2x 是中央逐像素裁切，不插值；DNG 仍全幅。
- 1:1/2.39:1 只改变 JPEG 输出与预览窗口，DNG 全幅。
- 取景裁切由 `preview_hook.c` 在 Wayland viewport 层完成，见 [取景管线](camera-preview.md)。

## 5. 前置条件与失败边界

- 仅支持已验普通拍照 profile/格式；不满足时走原厂路径。
- `photo-features` 位决定是否允许 JPEG 返回处理；`photo-crop.supported` 必须为 `2` 才允许裁切。
- `/run` 空间不足、LUT 缓存失效、编码超时、writer ABI 不匹配时回退原厂；不阻塞快门/服务。
- 不处理录像、Burst 增补、相册编辑；这些是独立边界。

## 6. 证据与限制

- 同机已验：1x/2x/1:1/2.39:1 实拍、JPEG+RAW、全解码、EXIF/XMP、相册索引（E01/E02/E09）。
- 本轮未重做 rc.27 主观色彩对照；不同固件/画幅/模式不外推。
- 源码：[camera_hook.c](../../capabilities/photo-enhance/standalone_2x/camera_hook.c)、[jpeg_return.c](../../capabilities/photo-enhance/standalone_2x/jpeg_return.c)、[native_jpeg_probe.c](../../capabilities/photo-enhance/standalone_2x/native_jpeg_probe.c)、[photo_geometry.h](../../capabilities/photo-enhance/standalone_2x/photo_geometry.h)
