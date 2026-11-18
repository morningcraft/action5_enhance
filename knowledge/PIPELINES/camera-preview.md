# 双屏取景

预览层与机身 GUI 是不同消费者。照片预览在受支持场景处理当前视频帧，双屏各自保留显示几何。GUI 负责菜单、取景框、LUT 状态和工程控件。

**路径**　相机预览帧 → 按需取景处理 → 后屏与前屏各自呈现；GUI → HUD 和菜单

**验收与边界**　双屏显示的 HUD 或截图可证明界面状态，实际调色另查渲染计数、LUT ID 和错误字段。Workbench 真机验收约 4.04 秒两屏各 121 帧，约 29.98 fps、零错误。

[源码](../../capabilities/photo-enhance/liveview_lut/lv_hook.c) · [证据摘要](../EVIDENCE/README.md) · [架构](../ARCHITECTURE.md)
