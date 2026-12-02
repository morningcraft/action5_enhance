# 照片 LUT

在受支持的普通拍照路径上，用 CPU 3D LUT 处理照片像素；不依赖原厂 LUT 文件服务接口。

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**证据等级**　源码与离线：CPU核/目录/metadata实现；同机：E02的像素对照与E09的尺寸/完整解码/元数据，证据强度不同。

## 1. 路径

```
用户 CUBE + 输入 profile
  → catalog.py 导入/校验/命名
  → LUT 目录（JSON+BIN 缓存）
  → 拍照时 camera hook 读取当前 id/浓度
  → libphoto_lut.so（CPU 逐像素 3D LUT）
  → 新 JPEG（主图/缩略图/回看图）→ 原厂 writer
```

## 2. 实现

- `photo_lut.c`：NV12→RGB→三线性 3D LUT 采样→RGB→NV12；支持 `matrix=601/709`、`limited=0/1`、1–8 线程。
- 浓度为 `identity + w×(lut-identity)`，`w=strength/100`；`strength=0`或identity LUT时，CPU核复制NV12像素；外围仍可能重新JPEG编码，不能声称JPEG字节等于原厂原图。
- 合法浓度：0–100，步长 10；底层设置默认id0/浓度60，非法设置保守关闭LUT；last-style/首个可见项用于明确的恢复/快切选择，不是把任意错误自动换成另一种风格。
- 实际使用的 LUT 名称、浓度写入 EXIF/XMP；相册可按元数据核对。
- 原厂 LUT 文件服务族（`set_*_lut_mode_v2` 等）不用于照片 CPU 路径；历史调用曾触发原厂断言，见 [DEAD_ENDS](../DEAD_ENDS.md)。

## 3. 输入编码边界

当前照片 CPU 路径处理的是 8-bit JPEG 前的 NV12 帧；matrix/limited 参数用于颜色矩阵/范围解释。D-Log M/HLG/10-bit 的 LUT 输入编码适配**不在**这条照片路径内，需单独验证，不能把视频 LUT 结论套到照片。

## 4. 资源与目录

- 仓库不分发 `.cube`/LUT 资源；用户自备，导入后进 catalog 缓存。
- 导入失败、文件损坏、目录为空时保留原厂路径；处理失败保留原厂返回路径；编码回调仍有有界等待，不能保证零额外延迟。
- 菜单名称有长度/字符过滤，避免注入控制字符。

## 5. 证据

- 同机：空目录可拍、导入首个 CUBE、开关对照像素差异、EXIF/XMP、1x/2x 与裁切组合、独立卸载（E02/E09）。
- 限制：单台实验机；未重做 rc.27 主观色彩对照；不同固件/画幅/模式各自验收。

源码：[photo_lut.c](../../capabilities/photo-enhance/photo_lut/photo_lut.c) · [lut3d.c](../../capabilities/photo-enhance/lut3d_runtime/lut3d.c) · [catalog.py](../../capabilities/photo-enhance/lut_catalog/catalog.py)
