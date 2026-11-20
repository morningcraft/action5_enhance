# Native slots：SD2 运行时与接续约定

2026-11-20。本阶段交付源码和离线闭环；现有 Foundation 0.4.2、四包和 rc.5/rc.6 候选没有加入此运行时。目标为新 Foundation `>=0.5.0,<0.6.0`、固定 AC204 profile。Workbench 安装集成为 SD3，取景示例与真实管线验收为 SD4。

## 开发、构建与包格式

```sh
tools/a5ext new demo --slot photo-geometry --output /tmp/demo
tools/a5ext build /tmp/demo --zig /path/to/zig
tools/a5ext pack /tmp/demo --output /tmp/demo.tar.gz
tools/a5ext validate /tmp/demo.tar.gz
tools/a5ext sign /tmp/demo.tar.gz --private-key developer-private.pem --output /tmp/demo.sig
tools/a5ext verify /tmp/demo.tar.gz --public-key developer-public.pem --signature /tmp/demo.sig
tools/a5ext plan /tmp/demo.tar.gz --public-key developer-public.pem --signature /tmp/demo.sig
```

编译器固定 Zig 0.16.0；目标 ARM64 ELF64 `.so`。geometry 模板实现中央裁切，其余新建 slot 是返回 ENOSYS 的占位，不能当作已有功能。构建要求干净输出，修改源码后先移除自己项目的旧 build 文件。`--host-fixture` 只供宿主测试，不会被真实根目录加载器接受。native `install/import-test` 当前明确拒绝，不能绕过 SD3 安装保护。

源描述 `capability.json` 经过 pack 转成 protocol 2 manifest，包含 `sdk.api/abi/profile/slots/libraries`、精确文件模式/SHA-256 和 Foundation 依赖。格式校验见 [capability_manifest.py](../runtime/capability_manifest.py)。归档仅含 manifest 和登记库；拒绝路径逃逸、符号链接、重复项、未知字段/slot、超限文件、错误架构、非允许的动态依赖及 RPATH/RUNPATH。仅允许 libc/m/dl/pthread/gcc_s/loader 等运行库，不允许直接依赖原厂库。

## 执行边界

[SlotManager](../runtime/capability_slots.py) 在控制线程验证签名并预热独立 worker；回调从不执行 dlopen、加载包或同步写日志。每包一个 worker，按包 ID、库名称排序；最多 8 包、每包 4 库。所有第三方 native 代码（含 constructor、info）都在 worker，绝不进入相机进程。

worker 先应用 Foundation 自有策略再加载库：Linux 降权到 uid/gid 65534、no_new_privs、seccomp 系统调用白名单；Mac 离线测试使用 Seatbelt。禁止文件写入、出站连接、派生进程；只读输入共享映射与受限输出副本用于数据交换。策略失败则拒绝加载；没有回退到不受限执行。签名证明信任来源，策略也不是完整的恶意代码安全沙箱。没有开放设备 API，命令 slot 目前只能处理传入 JSON/计算，不能据此操作相机硬件。

父进程验证返回长度、预览布局、几何矩形及 JSON 对象。JPEG 仅检查标记、尺寸与首尾结构，不能替代完整解码；后续实际 JPEG 适配器必须保留原有成片校验/写回保护。输入不会被第三方库改写，回退时调用方继续用原始数据和原厂路径。

预算固定为 JPEG 80 ms、preview 8 ms、geometry 1 ms、GUI 初始化 100 ms、command 5 s，按一次 slot 链总计；等待使用单调时钟截止时间，忙碌/未就绪直接返回回退。普通错误连续三次熔断；超时、进程崩溃、协议越界立即熔断并终止 worker，不重启相机服务。成功清连续错误计数。同一 boot、同一归档 SHA 保留熔断，换包或新 boot 才重新尝试。不要删除状态文件来自动重试坏包。

截止时间能限制对失控 worker 的等待，不能提供宿主调度、内存复制或整个相机回调的硬实时保证。尤其 1 ms 几何预算可能因进程调度而回退；本机功能测试不证明目标机吞吐、时延、功耗或实时达标。

## Foundation 部署合同（待新版本安装器接入）

SD3 的具体安装/Workbench 合同见 [SD3_TASK.md](SD3_TASK.md)。

目标目录：

| 文件 | 用途 |
| --- | --- |
| `/data/local/a5-2x/active-packages.json` | root 控制的 protocol 2 清单；Foundation 版本及 native manifest |
| `/data/local/a5-2x/capabilities/<id>/*.so` | 已安装库，0644；清单与签名归档哈希一致 |
| 同目录 `package.tar.gz`、`package.sig` | 原始已签归档及 64-byte Ed25519 签名，0600 |
| `/data/local/a5-2x/foundation/native-trust/*.pem` | 操作者独立核对的 Ed25519 SPKI 公钥；能力包不能自带信任锚 |
| `/data/local/a5-2x/foundation/liba5_capability_policy.so` | 自有策略库，须在 Foundation 文件清单内固定哈希/模式 |
| `/run/a5-2x/sdk/status.json` | schema `a5-native-slots/v1`，loaded/fused/failures/calls/last_error/归档SHA |
| `/data/local/a5-2x/logs/sdk/<id>.log` | 16 KiB 日志及最多一个 `.1` 轮转文件 |
| `/run/a5-2x/sdk/native.sock` | Foundation 自有 C 转发通道，0600，与锁记录绑定 |

生产路径只接受 Linux Root、非可写父目录、无间接路径；fixture 必须显式声明隔离根和 boot。签名由系统 libcrypto 的 Ed25519 实现验证，库或算法不可用会拒绝加载。需在 SD3 确认目标机 libcrypto 可用版本/许可，不随本阶段嵌入 OpenSSL 二进制。

策略库和 C 转发库分别用以下命令构建；输出路径由调用者管理：

```sh
python3 tools/build-capability-runtime.py --zig /path/to/zig --output /tmp/liba5_capability_policy.so
python3 tools/build-capability-runtime.py --zig /path/to/zig --client --output /tmp/liba5_foundation_slots.so
```

[a5-native-slots.service](../runtime/a5-native-slots.service) 只是新 0.5 包的部署模板，尚未写入旧 build/layout、未 enable。它运行 [capability_broker.py](../runtime/capability_broker.py)。C 接口见 [a5_foundation_slots.h](include/a5_foundation_slots.h)：open/close 在控制路径调用，close 前先停止并等待所有本会话调用；忙碌直接返回 EBUSY。数据经共享映射传递；失联/超时会废弃会话，不能把迟到响应配给下一帧。出错时 out_size=0，原始数据/几何输出不变。

本阶段 C→broker→worker 已离线调用，**尚未从原厂 JPEG/preview/GUI/a5CLI 回调接入**。GUI 仅验证注册函数生命周期，传 package ID 和 NULL opaque；SD1 ABI 没有页面描述返回结构，尚不支持真正新增页面或 20 ms 页面回调。实际 GUI 必须先补 Foundation 自有页面模型桥，不能传原厂指针到 worker。现有四包继续走原实现。

安装器在提交文件/清单和公钥后，应在安全的生命周期边界启动此服务/建立会话；卸载需先停止新调用、关闭会话和 worker，再删除登记文件。现有加载的快照不会因磁盘删除即时撤销，重建运行时后不会再加载已卸载包。SD3 还需处理旧 tool SDK 的 Foundation `<0.5.0` 依赖范围，不能默认声称其兼容 0.5。

## 验证与证据等级

[离线测试](../../tests/test_native_runtime.py) 实际编译/签名/加载宿主动态库，验证五类调用、输入只读、超时/崩溃隔离、签名及目录校验、熔断、状态/日志、C 转发和旧版本禁用。ARM64 策略/转发库可交叉编译；Linux 降权/seccomp 尚未在目标 Linux 执行，目标 libcrypto、相机适配器、实帧预算及 GUI 页面均待验。没有访问、安装或唤醒实验机。

实现依据：[OpenSSL Ed25519 验签接口](https://docs.openssl.org/3.0/man3/EVP_DigestVerifyInit/)、[Linux seccomp 文档](https://www.kernel.org/doc/html/latest/userspace-api/seccomp_filter.html)。seccomp 只是限制系统调用的组成部分，不等同于完整沙箱。
