# 目标 Python 缺扩展兼容层 spike

2026-11-29；独立实验，未接入 Foundation/host/helper，不属于发行输入，不生成 target.8。

结论：本机 arm64 Darwin 的 Python 3.10.20 与3.14.3，在强制缺少 fcntl/mmap/resource 的进程中，纯 Python/ctypes 能跑通实际用到的 syscall 路径。无需先编译 Python 扩展。**尚未证明 Linux/aarch64 或相机最小 Python 3.10.13 可运行**；本机没有可用 Linux 执行环境，Linux AS 限制分支明确未跑。

## 复现

```sh
python3 -B spikes/target_python_compat/verify.py
# 同样可直接使用本机独立Python3.10解释器，不安装或修改系统Python。
```

harness在当前进程及全部子进程强制阻断三模块导入，验证真实libc调用；不以标准库成功导入冒充fallback。所有文件是临时私有fixture；资源上限仅在可丢弃子进程下降，父进程上限前后逐项比较不变。只读故障测试有意令自己的子进程SIGSEGV/SIGBUS，CORE=0，不触及相机或其它进程。

## 三条路径

| 路径 | 本机实证 | 明确限制 |
| --- | --- | --- |
| flock | 独立进程LOCK_EX+NB冲突、dup持锁生命周期、所有者退出后内核释放 | 只支持SH/EX/UN及NB；不是完整fcntl/ioctl模块 |
| shared mmap | Unix SCM_RIGHTS传两份16MiB FD；父RW/子RO输入、子RW/父RO输出；跨进程内容互见、原输入不变；原生指针写RO页被内核终止；4GiB稀疏偏移、越界/坏fd/关闭后访问拒绝 | SharedMap支持当前runtime的固定切片读写和显式指针loan；**不导出Python buffer protocol**，不是mmap.mmap完整替代 |
| resource | 子进程CORE=0、FSIZE=0、NOFILE=64读回，实际write/open得到EFBIG/EMFILE；父进程不变 | Linux专属AS=256MiB/512MiB映射失败分支已写，Darwin明确跳过，未将RSS/AS差异当作Linux通过 |

## ABI与边界

只允许64位Linux aarch64/x86_64、Darwin arm64/x86_64。显式ctypes argtypes/restype/use_errno；映射失败以MAP_FAILED识别，flock冲突保留BlockingIOError，EINTR重试，unsupported平台/参数fail closed。rlim_t取uint64、off_t取int64；Darwin实证包含4GiB偏移，Linux仅据本机Zig所带glibc头文件核对常量/结构声明，不能替代目标ABI测试。

常量依据：本机Darwin SDK sys/resource.h（rlim_t uint64、CORE4/FSIZE1/NOFILE8/AS5），Zig generic-glibc bits/resource.h（CORE4/FSIZE1/NOFILE7/AS9）。验证结果打印指针8、off_t8、rlimit结构16；这些尺寸本身不是跨系统实跑证明。

SharedMap的切片操作与close用RLock序列化，活跃指针loan期间拒绝munmap；重复close安全。调用者仍须保证C指针不逃逸loan、backing file固定大小且为框架自有，不能防止外部root截断文件引起SIGBUS。未实现seek/read/write/flush/匿名映射/任意buffer exporter。Python3.10普通类不能像C扩展那样直接提供原生buffer protocol；本spike显式拒绝memoryview(SharedMap)，不伪造兼容。

当前源码审查：capability_slots/broker/command实际使用mmap构造、切片和close；worker已经用ctypes libc.mmap，只从mmap导入常量。因而这些具体路径可以用小型显式API适配，无需立刻取得完整buffer exporter。若后续接入发现必须把wrapper直接交给memoryview或ctypes.from_buffer，则需改调用点/严格loan或另评估编译扩展，不应偷偷降级为复制传输。

## 后续接入前的门

1. 在独立Linux/aarch64、Python3.10环境运行相同harness（特别AS、libc符号/errno/off_t）；再按单独授权考虑目标验证，本轮不连接相机。
2. Foundation三个import路径及worker常量/limit调用显式改用受控compat命名空间，不向sys.modules注入假标准库。补buffer所有权、worker崩溃后unmap、broker并发清理、锁接管与信号/超时回归。
3. 检查最小Python的其它必需扩展，例如socket/array/select/_posixsubprocess/ctypes本身；本spike没有证明完整preview模块已能导入或helper START。
4. libc mmap必须在seccomp前创建；setrlimit在载入扩展前应用并核对，不能因兼容层失败而跳过安全限制。所有签名/cohort/生产OFF/原子锁/300s/nonce边界照旧。

在上述门通过之前，不生成新Foundation或target.8，不宣称marker/双屏/8ms/功耗通过。当前没有需要转向编译扩展的失败证据，只是尚缺Linux/目标实证。
