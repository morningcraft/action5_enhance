# 照片处理管线

> 证据等级：实现细节为源码复核；既有离线/同机结论按EVIDENCE标注，不表示本轮新设备测试。

适用普通拍照路径（非录像、非相册编辑）。当前LUT已覆盖已验M/L的4:3、16:9普通单拍；2x支持L(4:3)与L(16:9)，1:1/2.39:1仍由L(4:3)派生，JPEG+RAW按已验L路径保留全幅DNG。所有结果都通过原厂保存/相册链路落盘；扩展不直接写媒体数据库。

## 1. 用户可见路径

```
拍照按键
  → 原厂 Camera/QMMF 生成 JPEG（硬件 JPEG 节点）
  → 扩展在返回路径替换/保留 JPEG
  → 原厂 JPEG/DNG writer 保存
  → 原厂相册索引（AC004.db）
```

- **不套 LUT、不裁切、不 2x**：`jpeg_return` 直接返回原厂 buffer。
- **套 LUT/2x/裁切**：扩展用本机 NV12 帧重新生成 JPEG（主图+缩略图+回看图），替换返回 buffer；原厂 writer 事务照常提交。
- **JPEG+RAW**：JPEG 按上述处理，DNG 仍由原厂生成全幅 CFA；扩展只修正 DNG 内嵌预览的声明尺寸。

## 2. 任务产生：qmmf-server 侧只读观察

`native_jpeg_probe.c` 注入 `qmmf-server`：

- 在原厂 JPEG 节点上用**进程内存内**的虚表替换做只读观察（不改原厂 buffer/格式/请求，服务重启后自动消失）。
- 读取本次拍摄的格式/尺寸，复制一份 NV12 帧到自有路径。
- 写 `/run/a5-2x/pending.job`：`magic/version/token/frame/zoom/reserved/lut_id/lut_strength/format/raw`。
- 仅在普通拍照条件匹配、feature 位允许、没有已占位job时发布；冲突即拒绝并disarm，不覆盖另一张未消费任务；异常时由 camera 侧回退原厂。

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**源码复核**：虚表字节偏移为0x98/0x120（两种initialize入口）及0xa8/0x240（两种ExecuteProcessRequest入口）；先核对四个原函数指针，再只在进程内换槽，仍调用原实现。不是“完全不写内存”，只读指的是请求/源图内容。

请求解析读取capture frame、sequence、输入端口数/数组和image format；只接受sequence1、主端口0、ready1、格式码3(NV12)、与所选输入规格一致的尺寸，输入端口数有上界。

| A5Job字段组（内部version2） | 含义 |
| --- | --- |
| magic/version、token/frame | 固定识别/version2、单调时钟token与原请求frame，用于配对而非媒体ID |
| zoom/reserved | zoom1/2；reserved含ROI/early/LUT/square/scope及shift5的输入格式位 |
| lut_id/strength/matrix/limited | 本次LUT快照、0–100十档；当前producer写601/full；消费者还校验合法值 |
| raw[192] | 自有NV12暂存路径，不是DNG或RAW格式开关 |

输入格式码1/2/3/4为L4:3/M4:3/M16:9/L16:9。pending.job以临时文件+不覆盖link发布，可能先于异步NV12写完；camera侧必须等待完整source/early编码回执。[布局与校验](../../capabilities/photo-enhance/standalone_2x/runtime.h)是内部ABI，不作为公共SDK。

## 3. 返回路径：dji_camera3 侧替换 JPEG

### 3.1 调用点

`camera_hook.c` 拦截 `gst_sample_get_buffer`：

- 符号在进程内拦截，但只对调用者库名含libgst_frwk_base、返回地址相对基址在[0xb220,0xb720)的JPEG样本处理，其他调用原样返回。
- 调用 `a5_jpeg_return(sample, original_buffer)`；失败时返回 original。

`jpeg_return.c` 的执行顺序：

1. 检查 `A5_FEATURE_JPEG`（= LUT \| 2x \| 裁切）与 `/run/a5-2x/enabled`；
2. 检查 sample 为 `image/jpeg`、尺寸等于预期输入；
3. 读取 pending job；检查 job 合法、消费锁（`consumer.lock`）不重叠；
4. 备份原厂 JPEG（`.stock.jpg`）；
5. 在 4 秒 deadline 内调用 `encode_frame.py`（独立子进程，不加载 DJI 预加载库）生成 `.return.jpg`；
6. `packet_buffer` 把新主图/缩略图/回看图装回原厂 JPEG 容器结构；
7. 用 weak-ref 释放临时 buffer。

已实现的校验/编码/组包失败分支返回原厂buffer，失败时会disarm并复位zoom；不把半截包交给writer。回调处理有最长4秒等待窗口，不承诺零快门延迟或任意ABI错误下服务不崩。

### 3.2 CPU 编码子进程

`encode_frame.py`：

- 输入：own NV12 帧（全幅或中央 ROI）、几何参数；
- 需要 LUT 时加载 `libphoto_lut.so`，调用 `a5_photo_lut_nv12_file`（CPU 3D LUT + 浓度混合）；
- 需要 2x/裁切时按 `photo_geometry.h` 的窗口裁切；
- 加载 `liba5_2x_camera.so` 的 `a5_photo_yuv_encode_*` 生成主图、thumb、screen 三份 JPEG；
- 输出状态文件，供 camera 侧判断成功/失败。

### 3.3 元数据

- `metadata_hook.c`：在 JPEG writer 调用上下文内按 token 匹配本次 writer，修正尺寸/摘要；
- `photo_lut_metadata.c`：写入实际 LUT 名称、浓度等 EXIF/XMP 信息；
- `dng_preview_metadata.c`：JPEG+RAW 时读取内嵌预览实际JPEG SOF尺寸，修正TIFF的预览宽高声明；不重写 RAW CFA。

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**源码复核**：packet是24字节大端索引头+三份JPEG，三对start/end采用闭区间，顺序为主图/缩略图/回看图；每份SOI/EOI、SOF尺寸及边界均校验。附加LUT说明来自匹配token/id/strength的`.lut.applied`回执，不只看用户曾选择的风格。

EXIF UserComment(0x9286)及XMP描述记录实际说明；裁切尺寸与2x的数字变焦/35mm等效字段在已匹配writer上下文处理。DNG修正只写TIFF两个预览IFD的四个宽高值，不改SOF、offset或CFA。writer的库来源/已知指令前缀、内存范围和TIFF布局均需匹配，详见[媒体写入](media-write.md)。

## 4. 几何

`photo_geometry.h` 的实测窗口（L 4:3 原图 7296×5472；L 16:9 原图 8000×4512）：

| 模式 | 窗口 (x,y,w,h) | 输出 JPEG | 预览缩略/回看 |
| --- | --- | --- | --- |
| 1x 全幅 | 0,0,7296,5472 | 7296×5472 | 160×120 / 960×720 |
| L 4:3 2x | 1824,1368,3648,2736 | 3648×2736 | 160×120 / 960×720 |
| L 16:9 2x | 2000,1128,4000,2256 | 4000×2256 | 160×90 / 1280×720 |
| 1:1 | 912,0,5472,5472 | 5472×5472 | 160×160 / 720×720 |
| 2.39:1 | 0,1210,7296,3052 | 7296×3052 | 158×66 / 960×402 |

- 2x 是中央逐像素裁切，不插值；DNG 仍全幅。L 16:9 2x 的原图是 8000×4512，输出 4000×2256，保留原厂方向标签。
- 1:1/2.39:1 只改变 JPEG 输出与预览窗口，DNG 全幅。
- 当前B路径的ROI/画幅窗口由lv_hook选样本，旧2x另有preview_hook viewport适配，见 [取景管线](camera-preview.md)。

## 5. 前置条件与失败边界

- 仅支持已验普通拍照 profile/格式；不满足时走原厂路径。
- `photo-features` 位决定是否允许 JPEG 返回处理；新增1:1/2.39:1要求photo-crop.supported为2及metadata-enabled；2x使用ZOOM/eligible门（L4:3 或 L16:9），不能把两者混同。
- `/run` 空间不足、LUT 缓存失效、编码超时、writer ABI 不匹配时回退原厂；回调等待有上限；不能将降级策略当作绝对稳定性保证。
- 不处理录像、Burst 增补、相册编辑；这些是独立边界。

## 6. 证据与限制

- 同机已验：1x/2x/1:1/2.39:1 实拍、JPEG+RAW、全解码、EXIF/XMP、相册索引（E01/E02/E09）；其中 2x 的既有同机证据是 L4:3。
- L16:9 2x 2026-12-08 同机实拍通过：横 4000×2256/Orientation 1、竖 4000×2256/Orientation 6、DigitalZoom=2、35mm=24；LUT 路径元数据正常。L4:3 2x/1x 已同机回归（3648×2736 / 7296×5472）；stock L16:9 2x、L16:9 2x+JPEG+RAW/DNG 已实拍，DNG 保持全幅 8000×4512。
- 本轮未重做 rc.27 主观色彩对照；不同固件/画幅/模式不外推。
- 源码：[camera_hook.c](../../capabilities/photo-enhance/standalone_2x/camera_hook.c)、[jpeg_return.c](../../capabilities/photo-enhance/standalone_2x/jpeg_return.c)、[native_jpeg_probe.c](../../capabilities/photo-enhance/standalone_2x/native_jpeg_probe.c)、[photo_geometry.h](../../capabilities/photo-enhance/standalone_2x/photo_geometry.h)
