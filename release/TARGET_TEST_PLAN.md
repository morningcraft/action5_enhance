# TARGET TEST / NOT FOR PUBLICATION

目标版本 **1.1.0-target.1**，渠道 `local-target-test`，`publishable:false`。仅供后续明确授权的实验机 Phase A 四包迁移/回滚；项目长期Ed25519签名只证明来源/完整性，不代表硬件验收或公开许可。Codex本轮只实现/生成候选，不连接设备。

## 安全默认

四包维持已离线验证的0.5.1字节。`native-adapters.json`仍为disabled/offline-only；新候选不开放adapter、native能力调用/安装、工程开关或设备准备/EDL。Phase B不在本候选范围。硬件验收字段必须为false/not-performed，macOSDeveloperID/公证未进行。

根release、Workbench内target-test.json和默认包build.json内marker三处策略由同一项目身份签名并匹配。缺失配置/签名、错误channel/布尔值、打开adapter、谎称硬件已验均拒绝。普通rc入口保持关闭，不能靠复制target配置混成公开版。

## 操作者入口

1. 先用独立可信公钥验候选。应用/Start-Camera先打开离线预览，展示不可忽略的TARGET TEST标识。Start-Offline可单独运行，fixture不枚举物理USB/ADB。
2. 操作者确认是**实验机而非stock/reference/首发机**，当前RootADB/空闲/双屏/电量散热充电正常，四包/设置/LUT/媒体索引已备份并有可用回滚锚点。
3. 输入`TEST-0.5.1-OFF`确认“实验机、已备份、允许四包0.5.1写入、adapters关闭”；再输入八位机身标识。此前不会读取设备。取消、缺少或错误输入均退出。
4. 入口仅只读匹配指定USB相机，显示身份/profile/Root/版本/挂起/native状态，并校验四包登记文件与健康快照。SDK残留运行、adapter提示、挂起事务、异常cohort等均停止，不自动修复或重装。操作者再次输入同一ID后才进入受限相机**计划页**；仍不会自动应用。
5. 确认仅在本次launcher进程、指定ID和签名策略下有效，不接受裸`node --camera`绕过。确认文件本机0600、短有效期、launcher PID/nonce绑定，退出删除。

## Phase A迁移与验收（需另行授权）

- 导入本批photo-enhance/devtools-ui0.5.1及签名，四包整组选择；先查看计划，核对实验机与新旧版本，再逐次确认应用。只允许完整0.5.1迁移或完整M6原组合回退，不允许native/局部卸载。
- 记录服务启动/前后屏与GUI、普通拍照、LUT、2x/裁切、JPEG+RAW、录像启停、关开机/关机充电；回读版本/健康/回执与原LUT/设置/媒体。签名/离线测试不代替这些真机证据。
- 使用本批`Action5-rollback-1.1.0-target.1.zip`或已验rc.1回滚包。回滚先关闭SDK调用并确保native账本空，再用**同一笔四包事务**恢复Foundation0.4.2 / a5CLI0.4.0 / photo0.4.1 / devtools0.4.0；独立核旧pub/原release/每包签名与manifest身份。
- 任何异常立即停止，先读提交回执/挂起状态再恢复，不重复未知是否提交的事务。不可用状态不强行唤醒，不刷机/恢复出厂，不写GPT/boot，不操作原厂对照机。

此候选只提供受限入口与签名回滚材料。Phase A通过后，才另做单独signed policy的preview adapter测试；JPEG/GUI renderer/Linux策略/libcrypto/预算/功耗与充电必须分别验收，不能在本版偷开开关。
