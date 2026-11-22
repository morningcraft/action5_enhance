# SD3 交接合同：新 Foundation 0.5 + native 能力包安装/Workbench

> 起点：SD2 `d296059`（离线运行时已交付；native `install/import-test` 明确拒绝）。
> 目标：让第一个 native capability 包可**离线闭环安装、启动、回退、卸载**，并在 Workbench 中可见/可校验；不接真实相机管线，不做 SD4 的取景示例。
> 约束：现有 rc.5/rc.6 已签候选不改写；SD3 产物作为新版本追加，重新生成候选源码快照。

## 1. 必须先定的两个模型

1. **native 能力包放哪本账？**
   - 现状：SD2 `SlotManager._state()` 只读 `active-packages.json` 的 `packages`，把带 `sdk` 的条目当能力包；四包清单没有 `sdk` 字段。
   - 建议：新增独立 ` /data/local/a5-2x/native-capabilities.json`（root/0600），只登记 native 包；`active-packages.json` 仍只含四包。SD2 loader/broker 改为读独立账本，避免四包 manifest 被第三方条目污染。
   - 若坚持并入 `active-packages.json`，必须证明 boot/health/依赖求解/卸载不会把 native 包误当四包；不推荐。
2. **Foundation 0.5 与旧四包/旧 tool SDK 的依赖**
   - 四包当前依赖 Foundation `<0.5.0`；Foundation 升 0.5 前必须同步升四包版本/依赖范围，并重跑四包基线，否则 Workbench 无法合法安装。
   - tool SDK 当前 `requires.foundation >=0.4.2,<0.5.0`；0.5 上要么把新 tool SDK 声明为 `>=0.5.0,<0.6.0` 并重打包，要么明确仍支持旧范围；不能默默让安装器忽略上界。

## 2. Foundation 0.5 包

- 版本：`0.5.0`（或经批准的 0.5.x）；`tools/build.py` 的 `VERSIONS`、`foundation/host/packages.py` 的布局/依赖同步。
- 新增 Foundation 自有载荷：
  - `capability_manifest.py`、`capability_crypto.py`、`capability_policy.c`（编译 `.so`）、`capability_worker.py`、`capability_slots.py`、`capability_broker.py`；
  - `liba5_capability_policy.so`、`liba5_foundation_slots.so`（Zig ARM64，固定 mode/SHA-256）；
  - `a5-native-slots.service`；
  - 保留 `boot.py`/`launch.sh`/`profile.json`/GUI 场景库。
- `foundation/host/packages.py` 的 `FOUNDATION` 闭集布局必须精确登记这些文件；`boot.py` 需要把策略库/C 转发库纳入启动校验（不能只按四包旧文件校验）。
- `a5-native-slots.service` 只在 0.5 新部署模板中出现，不 enable 到旧候选；broker 的 root/trust-dir/socket 路径必须由 Foundation 文件拥有。
- 不把第三方库加进 `launch.sh` 的原厂 `LD_PRELOAD`；C 转发库是 Foundation 自有，第三方只在 worker。

## 3. native 安装事务

Workbench/`a5ext` 需要新增 native install 路径（不能只开放导入按钮）：

1. 校验归档：`capability_manifest.archive_bytes` + Ed25519（操作者信任锚） + ABI/profile/slot/库架构/依赖白名单。
2. 校验目标：Foundation >=0.5 ready、目标 profile、无挂起事务、维护状态空闲；不要求相机服务停启，但安装后 broker 重新加载应由安全生命周期触发。
3. 事务范围：`capabilities/<id>/{package.tar.gz,package.sig,*.so}` + 独立 native 账本；**不写**四包清单、systemd、用户媒体。
4. 信任锚：`foundation/native-trust/*.pem` 由操作者/安装器显式登记，不能来自能力包；登记/移除要审计和回退。
5. 回退/卸载：先停新调用/关闭会话/worker，再删除登记与载荷；已加载快照必须说明重建后生效；失败不得半删。
6. 旧 tool SDK：更新依赖范围/重打包策略；native 包 kind `capability` 与 tool 包 `kind=sdk-tool` 分开校验。

## 4. Workbench

- 导入/计划/应用支持 native `.tar.gz + .sig`；计划页显示包 id、slot、ABI/profile、库哈希、将写入的路径、是否需要 Foundation 0.5、是否登记信任锚。
- 未签名/错签/未知 slot/ABI/profile/路径/权限/依赖拒绝；错误不能伪装为成功。
- SDK 面板（可选但建议）：已安装 native 包、加载/fused/失败计数、归档 SHA、日志入口；只读状态，不提供任意 shell。
- 旧四包 UI 行为不变；0.4.x Foundation 下 native 导入必须明确拒绝。

## 5. 测试（离线）

- 新 Foundation 0.5 fixture：健康、active 清单、boot 校验、broker 启动、C 转发。
- native 安装/回退/卸载/中断恢复；签名、ABI/profile、路径逃逸、信任锚、旧 0.4 拒绝。
- 四包重建：Foundation 0.5 + 依赖升级后逐归档匹配新 baseline；旧 0.4 候选不再被改写。
- Workbench 计划/应用负向用例；native 包不得进入四包账本。
- 全部离线；无设备/无相机；不自动签名正式候选。

## 6. 验收命令

```sh
A5_ZIG=/path/to/zig python3 -B -m unittest discover -s tests
python3 -B -m unittest discover -s capabilities/a5CLI
python3 tools/build.py --zig /path/to/zig --output /tmp/a5-foundation-05
# 另自写 native 安装 fixture 用例，见 §5
```

## 7. 明确不做（SD4 再做）

- 真实 JPEG/preview/GUI/a5CLI 回调适配器；
- GUI 页面描述协议/20 ms 页面回调；
- `example-preview-marker` 真机角标；
- 目标 Linux seccomp/libcrypto/预算/功耗实测；
- 正式发布签名、公开候选、设备唤醒。

## 8. 交付格式

- 代码/测试/安装事务一个 commit；Workbench UI 可另 commit；PLAN/NATIVE_RUNTIME 更新一个 docs commit。
- 交付回执写：新 Foundation 版本、四包新版本/依赖、native 安装 API、拒绝矩阵、测试计数、未验项。
- 不修改已签 rc.5/rc.6；新候选由 Lead 在知识库/SDK 稳定后统一重建。


## 9. SD3 交付记录（2026-11-22）

本文§1–8为本次执行合同；已按离线范围完成。四包0.5.0、独立native账本、持久生命周期服务、签名/公钥事务、Workbench开发界面及负向/恢复矩阵已落地。主271发现/257通过/14条件跳过，CLI34；原四包/新native源码和独立Workbench浏览器通过。[当前实现合同](NATIVE_RUNTIME.md) · [实施状态](PLAN.md#13-sd3-当前进度2026-11-22)。

新基线`release/native-sdk-baseline.json`供源码复建比对，旧`verified-baseline.json`与rc.5/rc.6保持原字节。真实相机native传输与unit启用策略、目标依赖/策略/性能和所有原厂回调仍待后续验收；不要把本页离线交付当成日常机已经升级。按§8由Lead统一生成正式新候选/源码快照；本次不自动进行该操作。
