# JPEG+RAW

在扩展照片处理开启时，保留原厂 DNG 的全幅 CFA，同时让 JPEG 使用扩展后的像素/几何；只修正 DNG 内嵌预览的声明尺寸，不重写 RAW 像素。

## 1. 路径

```
拍照
 ├─ 原厂 DNG writer → 全幅 DNG（7296×5472 CFA）
 └─ 扩展 JPEG 返回路径 → 处理后的 JPEG（LUT/2x/裁切）
原厂 muxer → 相册
```

- JPEG 按当前设置处理（LUT、2x、1:1、2.39:1）。
- DNG 保持原厂全幅，不跟随 JPEG 裁切；RAW 像素不被扩展修改。
- JPEG+RAW feature 需要显式开启；关闭时只保留原厂 JPEG/RAW 行为。

## 2. DNG 预览修正

`dng_preview_metadata.c` 只处理原厂 DNG writer/muxer：

- 在 writer 调用上下文按 token 读取 JPEG 的 SOF 前缀；
- 修正 DNG 内嵌缩略图/回看图的 IFD 尺寸/偏移；
- writer ABI 不匹配或读取失败时跳过修正，保留原厂 DNG；
- 不打开/重写 RAW 数据，不改变 CFA/曝光元数据。

<!-- CODEX-SUPPLEMENT: 补 writer 识别/ABI 校验条件、IFD 修正字段和失败回退的准确范围 -->

## 3. 证据与限制

- 同机：1x/2x、宽幅 JPEG+RAW、DNG 全幅与预览、相册可见（E02/E09）。
- 未验：其他 RAW 格式/压缩、长时间连拍、其他固件。
- DNG 预览修正依赖原厂 writer ABI；升级固件必须重新验证。

源码：[dng_preview_metadata.c](../../capabilities/photo-enhance/standalone_2x/dng_preview_metadata.c) · [metadata_hook.c](../../capabilities/photo-enhance/standalone_2x/metadata_hook.c) · [photo_features.h](../../capabilities/photo-enhance/standalone_2x/photo_features.h)
