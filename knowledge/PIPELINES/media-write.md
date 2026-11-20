# 媒体写入与相册

> 证据等级：实现细节为源码复核；既有离线/同机结论按EVIDENCE标注，不表示本轮新设备测试。

扩展不直接写AC004.db，也不在外部另触发一次保存；writer hook会透传原厂保存调用；照片/视频由原厂 writer 事务提交，扩展只在返回路径替换 JPEG buffer 或修正元数据。

## 1. JPEG 路径

1. 原厂 JPEG 节点出图；
2. `jpeg_return` 生成新主图、缩略图、回看图，并装回原厂 JPEG 容器（`jpeg_packet.c`）；
3. 原厂 `libdcam_jpeg_file_writer` 在自己的事务中落盘；
4. 原厂相册索引更新。

- 主图 SOF 是实际尺寸的权威来源；扩展不依赖外部数据库确认尺寸。
- 缩略图/回看图由同一几何生成，各自的声明尺寸与各自JPEG SOF相符，不是三份都声明成主图大小。
- 返回处理失败的明确分支保留原buffer；原厂writer若自身失败，仍需报告原失败，不能保证所有异常都会保存成功。

## 2. DNG / JPEG+RAW

- DNG 由原厂 DNG writer 生成，保持全幅 CFA（当前 7296×5472）。
- JPEG 被扩展处理后，DNG的TIFF预览宽高声明可能与嵌入JPEG的真实SOF不符；`dng_preview_metadata.c` 在 writer 调用上下文内读取预览SOF并仅修正TIFF预览IFD宽高，不重写 RAW 像素。
- 修正失败时回退原厂 DNG 预览；照片仍可保存。

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

## 3. 容器和writer的实际边界

`jpeg_packet.c`解析24B头的三组大端32位闭区间start/end：主JPEG、THM、SCR。组新包时重建索引和三个JPEG，而不是只替换文件开头；尺寸/SOI/EOI及区间不重叠检查失败则不返回新包。

`metadata_hook.c`把已成功生成的结果与writer staging主图关联，结合token、实际宽高及忽略APP/COM可变段的JPEG内容签名，避免元数据跨帧。TLS上下文和有界登记表不是对任意writer地址的通用适配。EXIF/XMP说明本身不能独立证明像素已调色。

DNG路径先由cam_write_dng_file在当前媒体卷配对读取THM/SCR的SOF前缀；dng_muxer_create_tiff先执行原函数，再检查库basename属于已知DNG writer/muxer、20B字段访问指令前缀、state/header/size/capacity边界。缺配对预览、ABI或TIFF布局不符时跳过修正，保留原函数结果。

`a5_dng_fix_preview_dimensions`检查DNG1.4、根预览与两个SubIFD、RAW7296×5472/CFA/未压缩布局及JPEG区间。所有验证后，只更新根预览和screen预览的ImageWidth(256)/ImageLength(257)四个内联值，不改StripOffsets/ByteCounts、原JPEG SOF或RAW数据。

## 4. 相册验证只读进行

`index_snapshot.py`用SQLITE_OPEN_READONLY打开内置卷MISC/AC004.db，通过SQLite backup API生成/run中的新私有副本，再在副本按本次新媒体文件核对索引。它不打开可写源DB，也不是SD卡所有布局的通用发现器。

文件完整解码、原厂相册可见、复制索引的行一致分别记录。E02有历史相册/RAW回看，E09本轮是JPEG解码/元数据/原媒体保留，不能把E09自动扩展成再次验证所有相册入口。禁止为让检查通过直接UPDATE媒体DB。

[writer源码](../../capabilities/photo-enhance/standalone_2x/metadata_hook.c) · [TIFF修正](../../capabilities/photo-enhance/standalone_2x/dng_preview_metadata.c) · [一致快照](../../capabilities/photo-enhance/standalone_2x/index_snapshot.py)

## 5. 验证方式

- 文件完整解码（JPEG/DNG）；
- SOF/CFA/预览尺寸与预期一致；
- EXIF/XMP 中 LUT 名称/浓度；
- 原厂相册可见且索引正确；
- 原媒体条目的路径/大小/mtime 不变。

同机证据见 E01/E02/E09；具体回执在 [证据索引](../EVIDENCE/README.md)。

源码：[jpeg_packet.c](../../capabilities/photo-enhance/yuv_photo_runtime/jpeg_packet.c) · [metadata_hook.c](../../capabilities/photo-enhance/standalone_2x/metadata_hook.c) · [dng_preview_metadata.c](../../capabilities/photo-enhance/standalone_2x/dng_preview_metadata.c) · [photo_lut_metadata.c](../../capabilities/photo-enhance/standalone_2x/photo_lut_metadata.c)
