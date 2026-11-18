# 照片 LUT

CPU 在受支持普通拍照路径对照片像素执行 3D LUT。浓度通过 LUT 与原色插值，成片记录实际名称及浓度。

**路径**　用户 CUBE → 缓存 → CPU 调色 → JPEG

**验收与边界**　同机已验开关对照、像素变化与 EXIF/XMP。输入编码相关的 LUT 仍需正确选择。Video LUT 不计入此能力。

[源码](../../capabilities/photo-enhance/photo_lut/photo_lut.c) · [证据摘要](../EVIDENCE/README.md) · [架构](../ARCHITECTURE.md)
