# JPEG+RAW

> 证据等级：实现细节为源码复核；既有离线/同机结论按EVIDENCE标注，不表示本轮新设备测试。

在扩展照片处理开启时，JPEG 按扩展后的像素/几何输出；0.4.14 起，JPEG+RAW 且 L16:9 2x 开启时会对原厂 DNG 的 16-bit CFA 做同窗口中央裁切；L4:3 与 1x 保持全幅。

## 1. 路径

```
拍照
 ├─ 原厂 DNG writer → 1x 全幅 / 2x 中央裁切 DNG CFA
 └─ 扩展 JPEG 返回路径 → 处理后的 JPEG（LUT/2x/裁切）
原厂 muxer → 相册
```

- JPEG 按当前设置处理（LUT、2x、1:1、2.39:1）。
- L16:9 2x 时 DNG 跟随 JPEG 做同窗口 CFA 裁切（8000×4512→4000×2256）；L4:3 与 1x 仍保持原厂全幅。
- JPEG_RAW feature开放对应能力并约束预览修正；用户仍须在机身选择JPEG+RAW，不是位一开就把每张JPEG强制变成DNG。

## 2. DNG 预览修正

`dng_preview_metadata.c` 只处理原厂 DNG writer/muxer：

- 在原厂保存调用上下文，按本次DNG路径配对读取THM/SCR预览JPEG的SOF前缀；
- 仅修正TIFF根预览与screen预览IFD的四个宽高值，不改偏移；
- writer ABI 不匹配或读取失败时跳过修正，保留原厂 DNG；
- 预览修正本身不打开/重写 RAW 数据；0.4.14 另由 encode_frame.py --crop-dng 在 writer 落盘后对 L16:9 2x CFA 做原子裁切，并更新尺寸/裁剪标签。

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**源码复核**：dng_muxer_create_tiff须解析到已知DNG writer/muxer库，前20B字段访问指令吻合；原函数成功后再检查header指针、size/capacity及上限。不是仅凭符号同名就改内存。

TIFF解析要求DNG1.4和已知三IFD布局：根JPEG预览、RAW CFA SubIFD、screen JPEG SubIFD，校验StripOffsets/ByteCounts、范围和不重叠。新宽高从真实SOF读出，修改仅ImageWidth/Length(256/257)内联值；旧IFD偏移、strip布局、JPEG SOF和RAW尺寸均不写。

ABI/配对sidecar/布局条件不成立就跳过修正并保留原writer返回码；这不同于承诺原厂保存必定成功。内存header修改发生在原writer准备提交的数据中，不是在落盘后重新打开DNG改文件。

## 3. 证据与限制

- 0.4.14 的 DNG 2x CFA 裁切：2026-12-09 真机 L16:9 2x+JPEG+RAW 已通过（DNG 4000×2256、ActiveArea/裁剪标签、DigitalZoom=2、35mm=24；日志 DNG_CROP_2X result=0）；回执 release/evidence/2026-12-09_dng_2x/RESULT.md。内嵌 JPEG 预览仍为原厂预览。
- 同机：JPEG+RAW 1x DNG 全幅/预览及相册回看见E02；E09仅复核普通1x/2x JPEG，不声称DNG 2x已真机验收。
- 未验：其他 RAW 格式/压缩、长时间连拍、其他固件；DNG 内嵌 JPEG 预览仍沿用原厂预览，不随 CFA 重新裁切。
- DNG 预览修正依赖原厂 writer ABI；升级固件必须重新验证。

源码：[dng_preview_metadata.c](../../capabilities/photo-enhance/standalone_2x/dng_preview_metadata.c) · [metadata_hook.c](../../capabilities/photo-enhance/standalone_2x/metadata_hook.c) · [photo_features.h](../../capabilities/photo-enhance/standalone_2x/photo_features.h)
