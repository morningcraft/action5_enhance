# 设备保护边界

- **Critical**。通过当前 USB 身份、显式目标和 profile 验证定位相机。媒体与其他设备属于用户数据。只操作本次归档和回执声明拥有的路径。
- **Critical**。拍照走已验证的普通拍照模式。历史试验表明 snapshot 动作会触发倒计时、休眠或服务切换。使用实际 JPEG 落盘、完整解码及服务状态证明出片。
- **Critical**。更新正在映射的模块前，先确认相机空闲和前后屏可以安全重载，然后停止消费者。服务重载后 USB 有时进入休眠，唤醒后先读设备侧该次回执。
- **Critical（EDL）**。设备准备只对实验机、使用用户自备且有授权的材料；不在 stock/reference 机上写 devinfo/ABL/userdata，不从他人设备复制备份。
- **Medium**。用户的 CUBE、照片设置和相册保留。只读能力使用 SDK 独立命名空间。设备温控和正常关机继续由原厂逻辑管理。
- **Medium**。发布素材仅包含授权的自有文件和脱敏结果。原厂文件、私有资源、工程镜像、原始反编译、用户图像和签名私钥留在对应持有者的本地环境。

依据 [事务实现](../foundation/host/file_transaction.py) 和 [实测](EVIDENCE/README.md)。

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**2026-11-20复核，不改上述硬约束**：E08已验证最终rc.5连续热重载零QS，异常失联仍应先查同次事务，不把反复QS当常规步骤。SDK的安装白名单不代表工具运行受沙箱隔离；Root工具的副作用仍由操作者授权。EDL写分区规则不因离线用例通过而获得真机执行许可。[工具SDK](CAPABILITIES/sdk-tools.md) · [生命周期](CAPABILITIES/package-lifecycle.md)
