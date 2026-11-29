> **2026-11-29：target.8/Phase B 暂停**。compat 快照保存于 `spike/foundation-python-compat` @32cc52b（标签 checkpoint-target8-compat-20261129）；不合并、不构建、不上机。当前优先解锁/安装 Web 工作台，见 `PUBLIC_WORKBENCH_PLAN.md`。

# TARGET TEST / NOT FOR PUBLICATION

> 2026-11-24 target.6候选更新：仅把USB重连提示与显式版本门带入新Workbench，四包及marker与target.5原字节相同；下方target.5 Phase A/影像、安装修复和重启A/B均保留为历史证据，不代表target.6或Phase B已上机。target.6仍test-only/default OFF/不发布，须DSH独立复核，真机另授权。

目标测试线当前为 **1.1.0-target.5**（已签、封存）与本轮构建目标 **1.1.0-target.6**（仅 Workbench USB 提示），渠道 `local-target-test`，`publishable:false`。仅供明确授权的实验机 Phase A 四包迁移/回滚；项目长期 Ed25519 签名只证明来源/完整性，不代表硬件验收或公开许可。

## 安全默认

四包为 **Foundation 0.5.3 + a5CLI/photo-enhance/devtools-ui 0.5.2**（target.5/target.6 同字节）。`native-adapters.json` 保持 disabled/offline-only；候选不开放 adapter、regular native 安装、工程开关或设备准备/EDL。Phase B 只在独立 signed policy 与另行授权下测试。硬件验收字段必须为 false/not-performed；macOS Developer ID/公证未进行。

根 release、Workbench 内 target-test.json 和默认包 build.json 内 marker 三处策略由同一项目身份签名并匹配；缺失配置/签名、错误 channel/布尔值、打开 adapter、谎称硬件已验均拒绝。普通 rc 入口保持关闭。

## 操作者入口

1. 先用独立可信公钥验候选。应用/Start-Camera 先打开离线预览，展示不可忽略的 TARGET TEST 标识；Start-Offline 可单独运行。
2. 操作者确认是**实验机而非 stock/reference/首发机**，当前 Root ADB/空闲/双屏/电量散热充电正常，四包/设置/LUT/媒体索引已备份并有可用回滚锚点。
3. 输入 **`TEST-0.5.3-OFF`** 确认“实验机、已备份、允许 target.5/6 四包写入、adapters关闭”；再输入八位机身标识。此前不读取设备。取消、缺少或错误输入均退出。
4. 入口只读匹配指定 USB 相机，显示身份/profile/Root/版本/挂起/native 状态，并校验四包登记文件与健康快照。SDK 残留运行、adapter 提示、挂起事务、异常 cohort 等均停止，不自动修复或重装。再次输入同一 ID 后才进入受限相机**计划页**；仍不会自动应用。

**重启提示**：相机重启后若主机看不到设备，重新插拔 USB 数据线，并在相机 USB 菜单选择“仅充电/进充电”，再点刷新；该现象在 0.4 与 0.5.3 上都可复现，不能据此判断系统未启动。

## Phase A 迁移与验收（需另行授权）

- 导入本批 photo-enhance/devtools-ui 0.5.2 及签名，四包整组选择；先查看计划，核对实验机与新旧版本，再逐次确认应用。只允许完整 target.5/6 cohort 迁移或整组回退，不允许 native/局部卸载。
- 记录服务启动/前后屏与 GUI、普通拍照、LUT、2x/裁切、JPEG+RAW、录像启停、重启后 USB 行为、关开机/关机充电；回读版本/健康/回执与原 LUT/设置/媒体。签名/离线测试不代替真机证据。
- 使用本批 `Action5-rollback-1.1.0-target.*.zip`。回滚先关闭 SDK 调用并确保 native 账本空，再用同一笔四包事务恢复 Foundation0.4.2 / a5CLI0.4.0 / photo0.4.1 / devtools0.4.0；独立核旧 pub/原 release/每包签名与 manifest 身份。
- 任何异常立即停止，先读提交回执/挂起状态再恢复；不可用状态不强行唤醒、不刷机、不写 GPT/boot、不操作原厂对照机。

## 当前证据与后续

- target.5 Phase A/影像/重启 A/B 已完成；target.5 Workbench 安装状态已修复，最终相机 0.4、无 Phase B。
- **本轮候选目标为target.6**；只加入Workbench USB重启提示和显式版本门，四包载荷不变；是否已构建/验签以Codex独立候选回执为准。
- Phase B 真机仍未授权；preview-frame/marker、目标 libcrypto、producer 重绑定、双屏角标、OEM renderer、8ms/功耗需分别验收；worker/JSON 事件不等于实际显示。
