# 照片处理管线

传感器和 ISP 由原厂管理，相机服务与 QMMF 交接原始图像缓冲。扩展在已验普通拍照条件下读取 NV12 数据，按选定几何提取 ROI，使用 CPU 3D LUT 改变 JPEG 路径像素，再交给原厂保存流程。RAW 仍由原厂生成。

**路径**　传感器 → ISP → NV12 → 可选 ROI 与 LUT → JPEG → 原厂保存与相册

**验收与边界**　处理条件与格式必须匹配。资源缺失或模式不支持时，扩展选择可用的原厂路径。验证从文件落盘、像素、尺寸、元数据和相机服务多方取证。FF23 已验 1x、2x、方幅、宽幅和 RAW。

[源码](../../capabilities/photo-enhance/standalone_2x/camera_hook.c) · [证据摘要](../EVIDENCE/README.md) · [架构](../ARCHITECTURE.md)
