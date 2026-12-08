# A5 ISP 流级 ROI 可行性与改造设计（草案）

日期：2026-12-08
状态：设计文档，未实现、未改动相机；本轮只做 2x 收口。
范围：照片/取景 2x 的 ISP 或流级 ROI，替代当前“全幅 NV12 + CPU 中央裁切 / 1280x720 viewport 裁切”的降采样 ROI。

## 1. 一句话结论

可以做，但不是 foundation 单独能完成的事：现有 EnableStreamCrop 总闸（A21）默认关闭，而且 A5 的 ZSL/JPEG 快照路径里没有组件把 zoom 翻译成裁切矩形；因此“打开总闸”本身不会产生 ROI。

最高性价比的候选是 Camera3/CHI 请求层的 ANDROID_SCALER_CROP_REGION / ANDROID_CONTROL_ZOOM_RATIO，让 ISP 在请求上完成取景裁切，再由 foundation 只负责 feature flag、fallback 和元数据。是否真正生效必须先用一次只读/受控实验证明，不能仅凭反汇编就写成已实现。

## 2. 名词与边界

- A5 CRI：本文指相机运行时请求接口（Camera Request Interface），即从 dji_camera3 / QMMF 到 CamX/CHI 的 capture request、stream 配置和 metadata 下发边界。仓库当前没有名为 CRI 的模块，本文是设计层命名，不是既有代码符号。
- foundation：本项目的机内运行时与 preload 层，包含 preview_hook、lv_hook、native_jpeg_probe、jpeg_return、metadata_hook、guard、capability package 合同和 /run/a5-2x 状态。
- ISP 流级 ROI：在 sensor/ISP 的 request 或 stream 配置阶段指定裁切矩形，让输出 buffer 本身来自 2x 窗口；不是把全幅帧读回用户态再做 viewport 或 CPU crop。
- 当前 ROI：照片 8000x4512 全幅 NV12 → 用户态中央 copy 4000x2256；取景 1280x720 共享 surface → wp_viewport 目的地裁切 640x360。两者都是下游降采样后的裁切。

## 3. 当前链路与瓶颈

~~~text
sensor mode22 (8192x6144 physical, L photo 8000x4512)
  -> CamX/CHI ZSL snapshot raw YUV (full L frame)
  -> qmmf-server / dji_camera3
  -> native_jpeg_probe: full NV12 /run/a5-2x/<token>.nv12
  -> 用户态 a5_nv12_copy_window_pipe: central 4000x2256
  -> early_encode / metadata_hook -> JPEG + EXIF + thumbnails
  -> preview: 1280x720 shared surface -> preview_hook wp_viewport -> 640x360
~~~

瓶颈不在 JPEG 编码，而在“先拿全幅、再在用户态裁”：照片要拷贝约 15MB 并等待全幅上游；取景虽然只显示 640x360，但源是已经降采样的 1280x720，细节上限受源分辨率限制；全幅流还占用带宽/内存。

如果 ISP 直接输出 4000x2256 / 640x360 的 2x ROI，照片可减少用户态 copy 和部分上游等待，取景可在同样 1280x720 输出尺寸下保留更多细节，且构图与成片严格一致。

## 4. 现有证据与硬约束

### 4.1 EnableStreamCrop 总闸

- tag：com.qti.camera.streamCropInfo.EnableStreamCrop，0/1/2。
- 写入：chi.override.so:0x189b34 从设置位域取 bit22 写入 ExtensionModule+0x410；默认 0。
- 消费：CameraUsecaseBase::CreatePipeline 在建管线时把总闸写进 metadata；feature2.generic 的 UpdateStreamCropEnable 只在总闸 ==1 时置 1/2。
- A21：现有相机配置下总闸恒 0；这是硬约束（记录在 action5_safety_mechanisms_总结.md，A21）。
- 单独打开总闸的预期：没有可观测变化，因为 ZSL 快照路径没有组件产生非全幅裁切矩形（见 4.2）。2026-09-28 已把“打开开关 = 新杠杆”的说法收回。

### 4.2 ROI 翻译器

- feature2.generic 在 OnPipelineCreate 创建 ChiMcxRoiTranslator，但真正产生裁切值的 PopulateConfigurationsForSensorModeChange 在 A5 实机 0 次触发。
- 当前 A5 快照 usecase（NONHDRRTMFSRB2YHDRT1JPEG）没有 zoom→region 的调用者；这就是“总闸开了也没矩形”的原因。
- 因此 CRI 必须新增请求层注入，不能只 patch 总闸。

### 4.3 其他已有判死/候选

- djiqmmfsrc 的 crop 属性：客户端写 c2dCropParam，但服务端 tag 未注册、消费者不存在，端到端死（D27）。
- 写盘步裁切：DjiInternalZSLYuv2Jpeg 只在 YUV 尺寸 == JPEG 尺寸时直编；Scaling 管线 0 次，写盘不能裁（D26）。
- sensor mode 切换：desired dims → sensor mode 的因果已被真机证伪；overrideForceSensorMode 全局强制已作废，不作为 ROI 方案。
- android.scaler.cropRegion / ANDROID_CONTROL_ZOOM_RATIO：全档案 0 次实测，chi.override.so 含 ANDROID_SCALER_CROP_REGION / cropInfo / streamCropInfo / activeArrayCropWindow 串；是候选，不是死路线。
- 预览 viewport：当前 preview_hook 已验证可工作（4:3/16:9 均通过），但它只是显示层裁切，不改变 ISP 输出。

## 5. 候选路线

### 路线 A（推荐先验证）：请求层 scaler crop，输出尺寸不变

- 在 CRI 的 capture request 上设置中央裁切矩形，等价于 Camera3 的 ANDROID_SCALER_CROP_REGION / ANDROID_CONTROL_ZOOM_RATIO。
- 输出 stream 仍为 1280x720（预览）和 8000x4512 或 4000x2256（照片）；若 ISP 按 crop region 后缩放到输出尺寸，则取景变清晰，照片若仍输出全幅则继续走用户态裁切。
- 优点：不动 stream 拓扑，不影响 JPEG 写盘；可以先只用于预览。
- 风险：CHI/CamX 是否接受该 metadata、是否在 ZSL 快照请求上执行；需要一次实验确认。

### 路线 B：请求层 crop + 输出尺寸改为 ROI 尺寸

- 预览 stream 配置 640x360（或 1280x720 但 crop region 中央），照片 stream 配置 4000x2256。
- 优点：真正减少带宽/内存/编码；照片可复用现有 2x 元数据链。
- 风险：QMMF/dji_camera3 的 stream 尺寸表和 usecase selector 固定；改输出尺寸会触发 pipeline rebuild、缩略图/回放/媒体索引兼容；风险远高于 A。

### 路线 C：只改 foundation 用户态（当前）

- 照片 CPU ROI + 预览 viewport；已交付。
- 不满足“ISP 流级 ROI”，但可继续作为所有 ISP 方案的 fallback。

## 6. A5 CRI 需要改什么

### 6.1 请求字段

建议在 CRI 的 request 结构增加可选 ROI，不改既有字段语义：

~~~text
A5CriRoi {
  u32 abi;            // 1
  u32 stream_mask;    // preview/still/video 位图，默认 preview|still
  u32 x, y, width, height; // active array 坐标，偶数对齐
  u32 zoom_ratio_q16; // 2x = 131072，仅诊断/一致性校验
  u32 flags;          // center / user / fallback
}
~~~

不要直接把 2x 写成一个全局 zoom 状态；ROI 必须随请求走，避免预览、拍照、视频互相污染。

### 6.2 请求注入点

- 在 dji_camera3 / QMMF 构造 CamX capture request 的位置加入 ROI metadata：
  - 优先使用标准 ANDROID_SCALER_CROP_REGION；
  - 同时设置 ANDROID_CONTROL_ZOOM_RATIO 作为诊断/兼容，二者必须一致；
  - 对 still request 和 preview request 分别设置，video 默认不设。
- 对 EnableStreamCrop：只在该请求的 streamMask 内允许；需要 patch ExtensionModule+0x410 或增加 request 级 override，不能全局常开，否则影响视频/其他 usecase。
- 如果 ChiMcxRoiTranslator 不消费标准 tag，需要在 feature2.generic 的 UpdateStreamCropEnable 后补一个最小 metadata→cropInfo 转译；这是 CRI 与 CHI 的边界，不是 foundation 能独立完成的。

### 6.3 生命周期

- 2x 切换时：不重建 sensor mode；只更新下一次 request 的 ROI。
- 若输出尺寸变化（路线 B）：需要 request flush / stream reconfigure / pipeline rebuild，必须在 CRI 层统一处理，不能由 foundation 直接改 buffer。
- 出错：ROI 无效、stream 不支持、 translator 未初始化时，CRI 必须返回明确的 unsupported/fallback，不得静默输出错误 FOV。

## 7. foundation 需要改什么

### 7.1 状态与 feature flag

- 新增 /run/a5-2x/isp-roi.status：{abi, enabled, streams, rect, source, fallback}。
- guard 只发布 2x 用户意图；ISP 是否接管由 CRI 回执决定；未接管则自动回退现有 CPU/viewport 路径。
- capability package 增加 isp-roi 能力声明和版本依赖；未安装 CRI 支持时保持当前行为。

### 7.2 preview_hook / lv_hook

- preview_hook：若 isp-roi.preview=true，不再对同一 surface 做 wp_viewport 2x 裁切，避免双重裁切；只做日志/健康检查。
- lv_hook：若 isp-roi.preview=true，跳过 1280x960 detail 的中央 ROI 分支；保留 4:3/16:9 的比例识别作为 fallback。
- 两条路径必须用同一个 isp-roi 状态文件，避免一个裁一个不裁。

### 7.3 照片链

- 若 CRI 输出已经是 4000x2256：native_jpeg_probe 不能再做 a5_nv12_copy_window_pipe；input geometry 改为 ROI 尺寸，early_encode 直接编码；metadata_hook 仍写 4000x2256/DigitalZoom=2/35mm=24。
- 若 CRI 只处理预览：照片链保持不变（当前 CPU ROI），这是路线 A 的最小改动。
- jpeg_return 的 input geometry 和 companions 必须与 CRI 实际输出一致；不一致时回退全幅原厂，不得产生错尺寸包。

### 7.4 测试与诊断

- c5 diagnostics / Workbench 增加 isp-roi 状态、实际 stream crop、fallback 原因。
- 离线：job/geometry/metadata 单测；CRI 回执 fixture。
- 真机：预览 FOV、照片中心 ROI、EXIF、Burst、DNG、视频回归、回滚。

## 8. 风险清单

1. A21 总闸是全局字段，patch 后视频/其他 usecase 可能被连带裁切；必须 request 级限制和回滚。
2. ZSL 快照路径当前没有 ROI 翻译调用者；只打开总闸是 no-op，必须同时补请求注入。
3. stream 尺寸变化会影响缩略图、回放、媒体索引、DNG 预览和 companions；路线 B 需要完整回归。
4. 电子防抖/EIS、镜头畸变、暗角、AF/AE 测光区域与 ROI 的叠加顺序未验证。
5. 竖拍 Orientation 仍是元数据方向，ROI 坐标必须按 active array 而不是显示方向计算。
6. 预览、照片、视频的 ROI 必须独立；不能复用同一个全局 zoom 状态。
7. 失败必须 fallback 到现有 CPU/viewport 路径，不能让用户得到错误 FOV 或错误尺寸。

## 9. 建议实施顺序

1. 只读/离线：确认 CHI/CamX 对 ANDROID_SCALER_CROP_REGION 的消费路径，找到 request 注入 API；不 patch。
2. 一次受控实验：在预览请求上加中央 ROI（不改输出尺寸），验证 FOV、细节、无 video 影响；失败即停止。
3. 预览-only 路线 A 产品化：CRI feature flag + foundation isp-roi 状态 + preview_hook/lv_hook 去重；保留 fallback。
4. 评估路线 B（照片输出 4000x2256）：只有预览验证成功且回归矩阵通过后才做。
5. 最后再考虑 A21 patch 的产品化；默认关闭，按 streamMask 开启。

## 10. 本轮结论

- ISP 流级 ROI 在原理上可做，但不能只靠 foundation：需要 CRI/CHI 的请求级 ROI 注入，且要面对 A21 总闸和 ZSL 无 ROI 翻译两个硬约束。
- 当前最值得验证的是标准 scaler crop metadata 路径，而不是继续扩大 viewport 裁切或改 sensor mode。
- 本文只定方案与改动面，不在本轮实现；当前 2x 仍以已验证的 CPU 照片裁切 + preview pump 作为交付路径。

## 11. 证据索引

- action5/notes/action5_G2_裁切通道_EnableStreamCrop机制.md
- action5/requirements/G2_lossless_2x_photo.md §9（D26/D27/A21）
- action5/notes/action5_safety_mechanisms_总结.md（A21）
- action5/notes/action5_2026_11_05_照片LUT提示_缺字根因与2x取景审计.md
- 本文相关源码：foundation/runtime、capabilities/photo-enhance/standalone_2x、foundation/sdk/include/a5_capability.h
