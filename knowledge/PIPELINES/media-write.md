# 媒体写入与相册

原厂文件写入链负责 JPEG、DNG 及媒体库。Photo 工具替换受支持的 JPEG 数据，加写有限的拍照 LUT 元数据，保留原厂相册和既有媒体。

**路径**　JPEG 负载与元数据 → 原厂写入 → 存储文件与相册索引

**验收与边界**　完整解码是 JPEG 通过条件。DNG 同时查 CFA 条带及内嵌预览尺寸。真机有 JPEG+RAW 同拍、相册与独立卸载证据。导出诊断时选取新文件或独立索引快照。

[源码](../../capabilities/photo-enhance/standalone_2x/jpeg_return.c) · [证据摘要](../EVIDENCE/README.md) · [架构](../ARCHITECTURE.md)
