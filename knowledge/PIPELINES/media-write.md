# 媒体写入与相册

扩展不直接写 `AC004.db` 或调用保存 API；照片/视频由原厂 writer 事务提交，扩展只在返回路径替换 JPEG buffer 或修正元数据。

## 1. JPEG 路径

1. 原厂 JPEG 节点出图；
2. `jpeg_return` 生成新主图、缩略图、回看图，并装回原厂 JPEG 容器（`jpeg_packet.c`）；
3. 原厂 `libdcam_jpeg_file_writer` 在自己的事务中落盘；
4. 原厂相册索引更新。

- 主图 SOF 是实际尺寸的权威来源；扩展不依赖外部数据库确认尺寸。
- 缩略图/回看图由同一几何生成，声明尺寸与主图一致。
- 失败时返回原厂 buffer，writer 保存原图。

## 2. DNG / JPEG+RAW

- DNG 由原厂 DNG writer 生成，保持全幅 CFA（当前 7296×5472）。
- JPEG 被扩展处理后，DNG 内嵌缩略图/回看图的 SOF 可能与实际不符；`dng_preview_metadata.c` 在 writer 调用上下文内读取并修正预览 IFD，不重写 RAW 像素。
- 修正失败时回退原厂 DNG 预览；照片仍可保存。

<!-- CODEX-SUPPLEMENT: 补 writer 识别/ABI 校验、DNG IFD 修正范围、相册索引的只读验证方法 -->

## 3. 验证方式

- 文件完整解码（JPEG/DNG）；
- SOF/CFA/预览尺寸与预期一致；
- EXIF/XMP 中 LUT 名称/浓度；
- 原厂相册可见且索引正确；
- 原媒体条目的路径/大小/mtime 不变。

同机证据见 E01/E02/E09；具体回执在 [证据索引](../EVIDENCE/README.md)。

源码：[jpeg_packet.c](../../capabilities/photo-enhance/yuv_photo_runtime/jpeg_packet.c) · [metadata_hook.c](../../capabilities/photo-enhance/standalone_2x/metadata_hook.c) · [dng_preview_metadata.c](../../capabilities/photo-enhance/standalone_2x/dng_preview_metadata.c) · [photo_lut_metadata.c](../../capabilities/photo-enhance/standalone_2x/photo_lut_metadata.c)
