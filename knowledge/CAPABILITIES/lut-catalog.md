# LUT 目录与导入

> 证据等级：实现细节为源码复核；既有离线/同机结论按EVIDENCE标注，不表示本轮新设备测试。

LUT 资源不随仓库分发；用户自备 CUBE，由 `catalog.py` 编译为按内容摘要命名的不可变缓存资源；目录索引、顺序及显示名可更新，供 Workbench/机内菜单按 id/名称/顺序读取。

## 1. 导入

```
用户 CUBE
  → 解析/校验（尺寸、数据、输入 profile）
  → 命名/排序/去重
  → lut-catalog.json + lut-catalog.bin（+ 视频 profile 的独立 BIN）
  → 原子发布索引/不可变资源（不是跨文件整目录瞬时提交）
```

- 生成 `lut-import-status.json` 与导入报告；失败时保留旧目录。
- 目录条目包含 id、显示名、顺序、输入 profile、资源哈希等；运行时按 id 查表。
- 内置标签/用户名称有长度和字符过滤；重名按导入规则处理。
- 机内扫描通过请求/完成 token 协调，避免并发写目录。

## 2. 运行时读取

- `lut_catalog.c` 提供 lookup/visible/first/generation/scan 接口；
- GUI 菜单和照片 LUT 使用同一目录；
- 当前设置保存在 `photo-lut.setting`（id + 浓度），非法设置保守关闭LUT；明确的恢复/快切选择可使用last-style/首个可见项；
- catalog 为空/损坏时照片路径回退原厂。

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**源码复核**：默认扫描内置/SD各自A5Enhance/LUT下的CUBE，有候选数/字节上限、真实挂载/目录与链接检查；TITLE只用于命名，不足以证明709/DLogM/HLG输入编码。照片目录固定photo-rgb-709，视频输入profile另由检查/来源证据管理，unknown不自动变成standard_rgb。

编译后按资源摘要合并alias，不是仅凭文件名去重。私有内置文件存在才合并保留id1–4；不随包提供大师资源，空目录没有这四份素材。用户id从next_id>=5递增，源丢失保留tombstone历史，不将id当排序编号复用。

名称优先有效用户display_name；源标题候选按内置存储优先于SD、路径casefold排序，有有效TITLE才采用，否则stem。显式display_order须每个已知id恰好一次；generation是发布变化标记，不是媒体编号。

scanner读/run/a5-2x/lut-scan.request的uint64 token，拍摄忙则延后，独立nice子进程启动扫描，去LD_PRELOAD/关闭继承fd，最长90秒；结果须匹配request_token和started_ns，状态ready/error。写lut-scan-result.json与lut-scan.complete，不拿旧成功回执冒充本次完成。

source stat签名含dev/inode/size/mtime/ctime，重挂载可改变inode并刷新检查缓存；这不等于LUT像素或用户ID变化。E09仅允许核实后的缓存差异，不能忽略任意目录变更。 [扫描调度](../../capabilities/photo-enhance/standalone_2x/catalog_scan_service.py)

## 3. 证据与边界

- 同机：导入首个 CUBE、菜单显示/选择、拍照元数据、目录重扫（E02/E09）。
- 图像资源（CUBE/3D LUT 数据）不进入仓库或公开候选；只保留导入代码、空目录结构和测试 fixture。
- 原厂 LUT 目录/用户目录的路径由设备所有者提供；跨固件路径可能变化。

源码：[catalog.py](../../capabilities/photo-enhance/lut_catalog/catalog.py) · [lut_catalog.c](../../capabilities/photo-enhance/standalone_2x/lut_catalog.c) · [input_profiles.py](../../capabilities/photo-enhance/lut_catalog/input_profiles.py)
