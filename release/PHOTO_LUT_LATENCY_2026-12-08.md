# 照片 LUT shoot-to-shoot 延迟分析（2026-12-08）

状态：基于本机 0.4.10/0.4.12 真机日志的实测与推断；不是受控曝光起点测量。
目标：解释“开 LUT 后第一张到能按第二张”的时间主要花在哪，列出可验证的优化路线，以及 QNN/DSP/GPU 是否值得用于这条链。

## 1. 结论摘要

1. 1x 全幅 LUT 的主要新增开销是 **用户态 LUT 转换 + 全尺寸 JPEG 重编码**；2x 因为先 ROI 再 LUT，只有约 1/10 像素量，LUT 约 50–60ms。
2. 0.4.12 把 LUT 线程从 4 提到 8；实际版本日志里 1x early encode 约 946→510ms、JOB 约 926→497ms，但这不是严格的线程 A/B，且高颜色压力帧的 4/8 线程差异很小（见 §2.4）。延迟收益要按内容相关理解，不能承诺所有场景都减半。
3. 1x 仍剩约 500ms 自有处理，长于原生 L Burst 最快 333ms 间隔，所以 **1x Burst+LUT 当前不支持**；2x Burst+LUT 四档 20/20 已通过。
4. QNN、DSP/HVX、GPU **目前不是延迟答案**：历史实测 10MP QNN 约 2.0s、DSP 约 3.6s，远慢于 CPU；GPU 还没有可用的照片 LUT 落地链。继续投入应先做 CPU NEON/流水线优化。
5. 上游原厂链路约 0.85–0.96s（请求→YUV/原 JPEG）仍是 1x 单拍的主要固定耗时；本轮没有改 MFSR/降噪/采集策略。

## 2. 实测拆解

数据来源：/run/a5-2x/runtime.log、/run/a5-2x/photo-lut.log。时间起点是 JOB_BEGIN（不是传感器曝光起点），因此不能当作按键到曝光延迟。

### 2.1 1x 8000×4512 LUT

| 版本 | LUT 线程 | LUT 转换 | ENCODE_EARLY | JOB 总时间 |
|---|---:|---:|---:|---:|
| 0.4.10 | 4 | 641.57ms（该次采样） | 946ms | 925.78ms |
| 0.4.12 | 8 | 178.85ms | 510ms | 496.82ms |

说明：两次不是同一场景的严格 A/B，LUT 采样受场景颜色复杂度影响；但 early encode/JOB 总时间在同尺寸、同代码路径下约减半，方向可靠。

### 2.2 2x 4000×2256 LUT

| 场景 | LUT 转换 | JOB 总时间（含编码/回存） |
|---|---:|---:|
| 2x 单拍/ Burst | 48–60ms | 约 127–145ms |

2x LUT 的像素量只有 1x 的约 1/10，且 ROI 后再做 LUT，因此能跟上原生 L Burst（1s3/3s9 的 333ms 间隔）。

### 2.3 上游/原厂固定耗时（历史 2026-10-30 基线）

- 1x 普通单拍：请求→YUV 约 853.8ms，原 JPEG 回调约 959.1ms，UI 忙态结束约 1070ms。
- 2x 旧版：YUV 约 848ms，原 JPEG 约 954ms，追加约 205ms，UI 结束约 1277ms。
- 0.4.12 的 2x 已把自有追加压到约 70–145ms；1x LUT 的追加仍约 500ms。

结论：1x LUT 的“按下一张”时间 = 原厂约 0.95–1.0s + 自有 LUT/编码约 0.5s（0.4.12），约 1.4–1.5s；2x LUT 约 1.0–1.1s；无 LUT 的 1x 约 1.0s。用户感知到的变慢主要来自 1x 全幅 LUT，而不是 2x。

### 2.4 线程数的受控压力测试

在同一个随机 NV12 输入（8000×4512 / 4000×2256）上直接调用 LUT 引擎，4 线程 vs 8 线程：

| 输入 | 4 线程 | 8 线程 | 输出 sha256 |
|---|---:|---:|---|
| 1x 8000×4512 | 793.69ms | 750.05ms | 4/8 相同 |
| 2x 4000×2256 | 197.86ms | 207.58ms | 4/8 相同 |

结论：8 线程不是线性加速；高颜色/内存压力下 1x 只有约 5% 提升，2x 甚至略慢。输出字节一致，说明 8 线程没有改变像素结果；但“用户觉得更快”不能单独证明线程数收益，需在同一真实场景做 4/8 对照。

## 3. 为什么 1x Burst+LUT 不能直接开

- 1s3/3s9 的原生 L Burst 间隔约 333ms。
- 1x 一帧 LUT+编码实测约 497ms（0.4.12），第二帧在单 pending job 上会 JOB_COLLISION_OR_IO，随后 RETURN_FALLBACK/DISARM。
- 0.4.12 因此把 Burst+LUT 限定在 2x；1x Burst 仍走原厂无 LUT，避免整包失败。
- 要做 1x Burst+LUT，至少需要：① 自有处理降到 <333ms；或 ② 多帧队列/异步回存；两者都不是只改 guard。

## 4. 已做优化

1. **2x 先 ROI 再 LUT**：LUT 像素量从 40MP 降到 9MP，2x LUT 约 50–60ms；这是 Burst+LUT 可行的关键。
2. **LUT 线程 4→8**：photo_lut.c 支持最多 8 线程；1x early encode 约 946→510ms，JOB 约 926→497ms。
3. **单 pending 保持**：没有为了 Burst 引入无界队列，避免多帧错配；2x 的 LUT 处理能在间隔内完成。
4. **失败回退**：LUT 失败只挂起 LUT，继续原 NV12 编码；Burst 仍保留 2x。

## 5. 还能做什么（按性价比）

### 5.1 CPU NEON/SIMD（首选）

current photo_lut.c 的 transform 是标量浮点；对 40MP 的 1x 是主要成本。把 YUV→RGB、域映射、三线性采样、强度混合、RGB→YUV 的 2x2 块路径做 NEON 向量化，理论上可再降 1.5–3 倍；需要逐像素等价测试和颜色门。风险：浮点顺序/裁剪差异需严格对照。

### 5.2 减少 1x 自有编码成本

当前 LUT 后还要做 8000×4512 JPEG 主图 + 两个 companions。可评估：
- 用硬件 JPEG 编码替代软件编码（需要 QMMF/JPEG 节点接口，不是 foundation 现有能力）；
- 只在 LUT 后编码主图，companions 复用原厂缩略图（需确认元数据/索引一致性）；
- 不要用降低 JPEG 质量换速度，除非产品明确同意。

### 5.3 异步/队列（仅当必须 1x Burst+LUT）

把 LUT+编码从 capture return 的阻塞路径中拆出，返回原厂 JPEG 占位或延迟写盘；需要新的多帧 job 生命周期、文件原子替换、相册索引/EXIF 一致性、失败回滚。风险远高于 2x Burst+LUT，不建议先做。

### 5.4 直接减少上游

原厂约 0.95s 的请求→YUV/JPEG 是最大固定项；除非改 MFSR/降噪/采集策略，否则共享上游无法靠 foundation 去掉。2x 的 4000×2256 已减少后段，但不减少上游。

## 6. QNN / DSP / GPU 评估

历史证据（action5/accelerator_bench/STATE.md 等）：

- QNN/HTP：10MP 64K 批次约 2.02–2.07s；CPU 约 161–168ms。QNN 当前比 CPU 慢一个数量级，不适合 shoot-to-shoot 延迟。
- DSP/HVX：10MP + 3 JPEG 约 3.619s；部分向量化只覆盖 blend，不覆盖完整三线性。
- GPU：没有成立的照片 LUT 计算链；GL/GBM 旧路线已被证伪/未闭环。
- MDP：视频链有约 20ms/帧的写回证据，但格式/颜色/照片协议/持续吞吐未闭环，不能直接当照片 LUT 后端。

因此，现阶段“部分走 QNN/DSP/GPU”不会解决 shoot-to-shoot，反而增加集成风险；先把 CPU LUT 的 NEON/流水线做好，再评估硬件后端。

## 7. 建议下一步

1. 保留 0.4.12 的 8 线程和 2x Burst+LUT；观察温度/功耗/长时间使用。
2. 做 photo_lut.c 的 NEON 标量等价实现，先离线逐像素对拍，再真机 1x/2x LUT 色差门；目标 1x 自有处理 <333ms。
3. 如果 NEON 后 1x 仍 >333ms，再讨论 1x Burst+LUT 的队列/异步方案；不要直接放开 guard。
4. 不同时启动 QNN/DSP/GPU 照片 LUT 新工程；它们目前没有延迟胜算。

## 8. 证据

- action5/notes/evidence/2026-12-08_photo_l169_2x_device/RESULT.md（0.4.10/0.4.12 日志、Burst+LUT 23 张）
- action5/notes/action5_2026_10_30_Burst与快门延迟.md（原厂/2x 上游基线）
- action5/notes/action5_2026_10_30_拍照LUT交付报告.md（LUT 单拍/Burst 旧边界）
- action5/accelerator_bench/STATE.md、qnn_lut_bench.md、dsp_native_lut/HVX_PHOTO_CANDIDATE.md
- action5_enhance/release/A5_ISP_ROI_DESIGN_2026-12-08.md（ISP ROI 设计）
