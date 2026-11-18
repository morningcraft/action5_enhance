# JPEG+RAW

同一次普通快门保存经过照片扩展的 JPEG 与原厂 DNG。DNG保留全幅 CFA，预览通过复用 JPEG 位图来保持画幅和颜色一致。

**路径**　一次快门 → JPEG 调色或裁切 + DNG 全幅 CFA

**验收与边界**　宽幅样本的 JPEG 为 7296×3052，DNG CFA 为 7296×5472、16-bit，两级嵌入预览尺寸吻合。

[源码](../../capabilities/photo-enhance/standalone_2x/dng_preview_metadata.c) · [证据摘要](../EVIDENCE/README.md) · [架构](../ARCHITECTURE.md)
