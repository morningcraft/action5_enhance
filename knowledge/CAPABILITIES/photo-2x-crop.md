# 2x 与新增画幅

4:3 L 的 2x 在 7296×5472 上取中央 3648×2736。L 1:1 为 5472×5472，L 2.39:1 为 7296×3052。机内取景与输出各自做几何处理。

**路径**　原厂图像几何 → 中央 ROI → JPEG 输出和取景

**验收与边界**　实机验证普通单拍。新增两种画幅以定焦 1x 为当前验证边界，其他规格的组合各自验收。

[源码](../../capabilities/photo-enhance/standalone_2x/photo_geometry.h) · [证据摘要](../EVIDENCE/README.md) · [架构](../ARCHITECTURE.md)
