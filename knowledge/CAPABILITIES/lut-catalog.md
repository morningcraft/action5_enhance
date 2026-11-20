# LUT 目录与导入

LUT 资源不随仓库分发；用户自备 CUBE，由 `catalog.py` 导入为不可变目录，供 Workbench/机内菜单按 id/名称/顺序读取。

## 1. 导入

```
用户 CUBE
  → 解析/校验（尺寸、数据、输入 profile）
  → 命名/排序/去重
  → lut-catalog.json + lut-catalog.bin（+ 视频 profile 的独立 BIN）
  → 原子替换目录
```

- 生成 `lut-import-status.json` 与导入报告；失败时保留旧目录。
- 目录条目包含 id、显示名、顺序、输入 profile、资源哈希等；运行时按 id 查表。
- 内置标签/用户名称有长度和字符过滤；重名按导入规则处理。
- 机内扫描通过请求/完成 token 协调，避免并发写目录。

## 2. 运行时读取

- `lut_catalog.c` 提供 lookup/visible/first/generation/scan 接口；
- GUI 菜单和照片 LUT 使用同一目录；
- 当前设置保存在 `photo-lut.setting`（id + 浓度），非法项回退到上次可见/首项；
- catalog 为空/损坏时照片路径回退原厂。

<!-- CODEX-SUPPLEMENT: 补导入 profile/命名/排序规则、内置与用户 LUT 的合并方式、scan token 协议 -->

## 3. 证据与边界

- 同机：导入首个 CUBE、菜单显示/选择、拍照元数据、目录重扫（E02/E09）。
- 图像资源（CUBE/3D LUT 数据）不进入仓库或公开候选；只保留导入代码、空目录结构和测试 fixture。
- 原厂 LUT 目录/用户目录的路径由设备所有者提供；跨固件路径可能变化。

源码：[catalog.py](../../capabilities/photo-enhance/lut_catalog/catalog.py) · [lut_catalog.c](../../capabilities/photo-enhance/standalone_2x/lut_catalog.c) · [input_profiles.py](../../capabilities/photo-enhance/lut_catalog/input_profiles.py)
