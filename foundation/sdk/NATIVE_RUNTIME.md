# Native slots：运行时与安装合同

SD4新增真实边界适配器、GUI模型桥/20ms事件与preview-marker离线基础，见[SD4_OFFLINE.md](SD4_OFFLINE.md)。新四包0.5.1，旧0.5.0/0.4仍保留版本化读取。真实adapter激活仍OFF，原厂GUI renderer/目标性能未验。

2026-11-22。SD3 已交付四包0.5.0、新安装事务和Workbench 1.1.0-dev的离线闭环。实验机四包0.4及rc.5/rc.6冻结候选不变。目标为Foundation `>=0.5.0,<0.6.0`、固定AC204 profile。真实相机传输入口、管线适配/GUI页面桥与目标性能仍待SD4前验收；当前native CLI/Workbench仅允许明确的离线fixture。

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

编译器固定 Zig 0.16.0；目标 ARM64 ELF64 `.so`。geometry 模板实现中央裁切，其余新建 slot 是返回 ENOSYS 的占位，不能当作已有功能。构建要求干净输出，修改源码后先移除自己项目的旧 build 文件。`--host-fixture` 只供宿主测试，不会被真实根目录加载器接受。SD3 已支持 fixture 的 native `install/import-test`，须显式 `--host-fixture` 和宿主策略；真实 `--camera` native 操作仍明确拒绝。

源描述 `capability.json` 经过 pack 转成 protocol 2 manifest，包含 `sdk.api/abi/profile/slots/libraries`、精确文件模式/SHA-256 和 Foundation 依赖。格式校验见 [capability_manifest.py](../runtime/capability_manifest.py)。归档仅含 manifest 和登记库；拒绝路径逃逸、符号链接、重复项、未知字段/slot、超限文件、错误架构、非允许的动态依赖及 RPATH/RUNPATH。仅允许 libc/m/dl/pthread/gcc_s/loader 等运行库，不允许直接依赖原厂库。

## 执行边界

[SlotManager](../runtime/capability_slots.py) 在控制线程验证签名并预热独立 worker；回调从不执行 dlopen、加载包或同步写日志。每包一个 worker，按包 ID、库名称排序；最多 8 包、每包 4 库。所有第三方 native 代码（含 constructor、info）都在 worker，绝不进入相机进程。

worker 先应用 Foundation 自有策略再加载库：Linux 降权到 uid/gid 65534、no_new_privs、seccomp 系统调用白名单；Mac 离线测试使用 Seatbelt。禁止文件写入、出站连接、派生进程；只读输入共享映射与受限输出副本用于数据交换。策略失败则拒绝加载；没有回退到不受限执行。签名证明信任来源，策略也不是完整的恶意代码安全沙箱。没有开放设备 API，命令 slot 目前只能处理传入 JSON/计算，不能据此操作相机硬件。

父进程验证返回长度、预览布局、几何矩形及 JSON 对象。JPEG 仅检查标记、尺寸与首尾结构，不能替代完整解码；后续实际 JPEG 适配器必须保留原有成片校验/写回保护。输入不会被第三方库改写，回退时调用方继续用原始数据和原厂路径。

预算固定为 JPEG 80 ms、preview 8 ms、geometry 1 ms、GUI 初始化 100 ms、command 5 s，按一次 slot 链总计；等待使用单调时钟截止时间，忙碌/未就绪直接返回回退。普通错误连续三次熔断；超时、进程崩溃、协议越界立即熔断并终止 worker，不重启相机服务。成功清连续错误计数。同一 boot、同一归档 SHA 保留熔断，换包或新 boot 才重新尝试。不要删除状态文件来自动重试坏包。

截止时间能限制对失控 worker 的等待，不能提供宿主调度、内存复制或整个相机回调的硬实时保证。尤其 1 ms 几何预算可能因进程调度而回退；本机功能测试不证明目标机吞吐、时延、功耗或实时达标。

## Foundation 0.5 部署与独立账本

SD3 的具体安装/Workbench 合同见 [SD3_TASK.md](SD3_TASK.md)。

目标目录：

| 文件 | 用途 |
| --- | --- |
| `/data/local/a5-2x/active-packages.json` | root 控制的 protocol 2 清单；只含四包，native绝不进入 |
| `/data/local/a5-2x/native-capabilities.json` | 独立root/0600账本：schema1/protocol2/profile/packages；每项包含manifest、archive_sha256、key_sha256 |
| `/data/local/a5-2x/capabilities/<id>/*.so` | 已安装库，0644；清单与签名归档哈希一致 |
| 同目录 `package.tar.gz`、`package.sig` | 原始已签归档及 64-byte Ed25519 签名，0600 |
| `/data/local/a5-2x/foundation/native-trust/*.pem` | 操作者独立核对的 Ed25519 SPKI 公钥；能力包不能自带信任锚 |
| `/data/local/a5-2x/foundation/liba5_capability_policy.so` | 自有策略库，须在 Foundation 文件清单内固定哈希/模式 |
| `/run/a5-2x/sdk/status.json` | schema `a5-native-slots/v1`，loaded/fused/failures/calls/last_error/归档SHA |
| `/data/local/a5-2x/logs/sdk/<id>.log` | 16 KiB 日志及最多一个 `.1` 轮转文件 |
| `/run/a5-2x/sdk/control.sock` | 自有生命周期控制，只支持status/quiesce/activate/shutdown；0600及独占锁/inode绑定 |
| `/data/local/a5-2x/native-journal/` | root/0700持久CAS日志、挂起事务和完成回执；与四包操作共用维护互斥 |
| `/run/a5-2x/sdk/native.sock` | Foundation 自有 C 转发通道，0600，与锁记录绑定 |

生产路径只接受 Linux Root、非可写父目录、无间接路径；fixture 必须显式声明隔离根和 boot。签名由系统 libcrypto 的 Ed25519 实现验证，库或算法不可用会拒绝加载。需在目标环境验收时确认机内 libcrypto 可用版本/许可，不随本阶段嵌入 OpenSSL 二进制。

策略库和 C 转发库分别用以下命令构建；输出路径由调用者管理：

```sh
python3 tools/build-capability-runtime.py --zig /path/to/zig --output /tmp/liba5_capability_policy.so
python3 tools/build-capability-runtime.py --zig /path/to/zig --client --output /tmp/liba5_foundation_slots.so
```

[a5-native-slots.service](../runtime/a5-native-slots.service) 已登记到新0.5闭集布局，运行[capability_service.py](../runtime/capability_service.py)，管理broker与worker。旧0.4归档仍由版本化布局读取；本轮不执行真实systemd enable/start。fixture使用受控独立常驻进程，Workbench退出后停止；不会用已过期的loaded回执冒充当前进程。C 接口见 [a5_foundation_slots.h](include/a5_foundation_slots.h)：open/close 在控制路径调用，close 前先停止并等待所有本会话调用；忙碌直接返回 EBUSY。数据经共享映射传递；失联/超时会废弃会话，不能把迟到响应配给下一帧。出错时 out_size=0，原始数据/几何输出不变。

SD4已把JPEG返回与owned RGBA显示副本边界接入自有桥（默认OFF），a5CLI有显式定向命令；GUI模型/事件走可选纯JSON扩展，旧NULL opaque注册保持兼容。未将模型渲染接入原厂GUI工具包，也未在目标机启用适配器。现有日常四包与候选不改写。

[native_device.py](native_device.py) 在Foundation ready、profile/文件哈希正常、无四包/native/tool挂起事务和idle维护边界下操作。先验签并生成可审查计划；暂停新调用、关闭会话/worker；持久化写入并回读；按新的独立账本重新加载，目标及原先健康的其余包均须健康，才提交。已知同归档的熔断包保持回退状态，不自动解除。任何新降级拒绝提交；失败恢复文件，即使某worker无法恢复也会显式报错并允许卸载故障包。四包变更也保存native服务上下文，恢复在stop后和resume后发生的进程中断。

默认卸载保留无引用信任锚供审计；`native-trust-remove` 显式删除未引用公钥并留事务记录。按包rollback按journal before恢复公钥集合，撤回该次新登记且无人引用的公钥；不能删除仍被其他包使用的公钥。私钥不复制到fixture/设备。native事务归档上限16MiB（文件事务/HTTP共同上限）；loader格式上限32MiB不能当作安装器承诺。

新tool API v1归档声明`>=0.4.2,<0.6.0`并以example-health0.2.0示范；旧`<0.5.0`工具继续拒绝在0.5运行/安装，四包升级也拒绝留下不兼容旧工具。

## 验证与证据等级

[离线测试](../../tests/test_native_runtime.py) 实际编译/签名/加载宿主动态库，验证五类调用、输入只读、超时/崩溃隔离、签名及目录校验、熔断、状态/日志、C 转发和旧版本禁用。ARM64 策略/转发库可交叉编译；Linux 降权/seccomp 尚未在目标 Linux 执行，目标 libcrypto、相机适配器、实帧预算及 GUI 页面均待验。没有访问、安装或唤醒实验机。

实现依据：[OpenSSL Ed25519 验签接口](https://docs.openssl.org/3.0/man3/EVP_DigestVerifyInit/)、[Linux seccomp 文档](https://www.kernel.org/doc/html/latest/userspace-api/seccomp_filter.html)。seccomp 只是限制系统调用的组成部分，不等同于完整沙箱。


## SD3 可复跑的离线流程

以下路径由开发者选择，所有输出放新目录。先生成开发者自己的Ed25519密钥，并独立核对公钥；本文不提供私钥。宿主需要系统libcrypto支持Ed25519；自动发现失败时，在本机进程环境用`A5_CRYPTO_LIBRARY=/path/to/system/libcrypto`显式指定。该依赖不随包捆绑，目标机可用性仍待验。

```sh
python3 tools/build.py --zig /path/to/zig --output /tmp/a5-sdk05
python3 tools/lifecycle.py --fixture /tmp/a5-sdk-device init
python3 tools/lifecycle.py --fixture /tmp/a5-sdk-device install /tmp/a5-sdk05/*.tar.gz
python3 tools/build-capability-runtime.py --zig /path/to/zig --host --output /tmp/a5-host-policy.dylib
tools/a5ext new demo --slot photo-geometry --output /tmp/a5-demo
tools/a5ext build /tmp/a5-demo --zig /path/to/zig --host-fixture
tools/a5ext pack /tmp/a5-demo --host-fixture --output /tmp/a5-demo.tar.gz
tools/a5ext sign /tmp/a5-demo.tar.gz --host-fixture --private-key developer-private.pem --output /tmp/a5-demo.sig
tools/a5ext plan /tmp/a5-demo.tar.gz --host-fixture --public-key developer-public.pem --signature /tmp/a5-demo.sig --fixture /tmp/a5-sdk-device
tools/a5ext install /tmp/a5-demo.tar.gz --host-fixture --host-policy /tmp/a5-host-policy.dylib --public-key developer-public.pem --signature /tmp/a5-demo.sig --fixture /tmp/a5-sdk-device
tools/a5ext status demo --native --host-fixture --fixture /tmp/a5-sdk-device
tools/a5ext uninstall demo --native --host-fixture --fixture /tmp/a5-sdk-device
tools/a5ext rollback demo --native --host-fixture --fixture /tmp/a5-sdk-device
tools/a5ext native-stop --fixture /tmp/a5-sdk-device
```

`import-test`接收与install相同参数，依次安装→实际读取运行时→卸载，返回四包baseline是否保持。`recover <id> --native --host-fixture --fixture ...`恢复native挂起事务；`native-trust-remove <sha256> --host-fixture --fixture ...`只删除未引用公钥。fixture的`.a5-native-fixture.json`明确固定宿主策略路径/哈希，放在易失run目录；不会把宿主库替换进已安装的ARM64 Foundation文件。该适配不适用于真实根目录。

Workbench本机流程：

```sh
node workbench/local-server.mjs --fixture /tmp/a5-sdk-device --bundles /tmp/a5-sdk05 --imports /tmp/a5-sdk-imports --trust-key developer-public.pem --native-host-fixture --native-policy /tmp/a5-host-policy.dylib
```

打开打印的本机地址，使用现有签名导入表单；计划显示ABI/profile/slots、库哈希、全部写入路径和公钥登记/撤回。SDK面板展示实际常驻进程的loaded/fused/失败数/归档SHA与只读日志。一次只操作一个native包，不能混入四包；0.4设备明确拒绝native导入。fixture模式的设备准备页完全不枚举/命令真实USB/ADB。无任意shell/回调调用入口。

验证入口：[安装/恢复/双包降级测试](../../tests/test_native_install.py)、[Foundation版本/启动校验](../../tests/test_foundation05.py)、[浏览器闭环](../../tests/workbench_native_browser.mjs)。预算测试允许宿主固定截止时间触发安全回退，不能据此声称1ms几何/8ms帧处理在目标机达标。SD4仍须验证目标Linux策略/libcrypto、真实回调/媒体与GUI页面能力；新候选/源码快照由Lead统一重建，未公开发布。
