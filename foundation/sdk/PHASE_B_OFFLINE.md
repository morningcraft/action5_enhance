# OFFLINE_CLOSEOUT：Phase B离线实现与限制

> 2026-11-24 P1/P2修正：新target.5为Foundation0.5.3 + 三包0.5.2（后三包原字节），修复worker退出/reap并发与设备时间域lease。以下target.2/3/4记录为历史；target.4复核未干净通过，已封存，真机Phase B未执行。正式实现边界以release/PHASE_B_CONTROL_TEST_PLAN.md最新版及Codex新回执为准。

2026-11-23。按OFFLINE_CLOSEOUT.md实施；本文件只描述Codex代码/fixture，不替代DSH/Lead的真机计划或发布批准。Phase A已由DSH在0.5.1验证，实验机终态0.4；本轮不连接/唤醒/写入任何设备，不修改其回执。新增运行时改变内容，因此新开发四包为0.5.2，保留0.5.1旧布局/基线/候选原字节；0.5.2不继承0.5.1硬件通过。

## WP1：空间守卫

`workbench/storage_gate.py`使用实际support/request/归档大小、有界tar member统计、已安装数据、journal前后备份和临时写入估算；常量集中，最低保留16MiB及64个inode是硬下限，不是实际apply门限。纯evaluate_storage在staging估算为0时15MiB失败、16MiB通过；实际required_bytes = 16MiB + estimate_transaction.estimated_staging_bytes，后者包含2MiB durable margin、support/request、archive/unpacked、journal和临时恢复写入。因此16MiB不能保证apply；目标验收必须比较storage_plan返回的实际required_bytes/required_inodes与free。任何不可用/负数/非整数状态fail closed，pending优先报恢复。

DeviceHost通过Root只读`statvfs('/data')`返回total/free/inodes，并只读统计登记文件/恢复快照大小。plan显示安全需求；apply再次估算且在创建任何run-*前拒绝不足。当前空闲字节变化不改变授权的包计划，但最低需求固定并在真正staging前重查。恢复使用已有journal，只计support与最大临时恢复文件，不重复收取新journal预算。

失败输出free/required/inodes/pending和“先recover或由操作者清理项目自有staging”提示。没有自动删除、没有任意shell入口，也不在此任务访问实际相机。极端空间为零时恢复也可能无法staging，须操作者先释放自有项目空间，不碰用户媒体/设置/LUT和保留回执。

## WP2：独立preview-only签名策略

本轮小修test-only候选目标1.1.0-target.3（已签target.2保留原字节），主渠道local-target-test/publishable:false。Phase A默认仍adapters disabled，迁移cohort更新为0.5.2。另含独立`phase-b-preview.json`及Ed25519签名、独立default build marker和root release绑定，子渠道local-target-test-adapter/phase B-adapter-acceptance；default_state=off、hardware=false/not-performed。仅允许preview-frame和sdk-example-preview-marker0.1.0精确归档SHA，不能打开JPEG/GUI/command/geometry。

`preview_session.py`在Foundation pin住的公开项目key下验证root、B policy和default marker三套签名/一致性、marker原签名、0.5.2健康cohort、生产policy仍OFF，以及新鲜operator/设备ID/boot/policySHA/nonce/过期记录。没有裸CLI激活入口；环境变量或旧`1\n`hint不被新production bridge接受。可信控制面必须先形成已确认测试会话；最高300秒，boot不符/过期拒绝，自动清除自己的hint/socket/worker。

会话不写regular native安装账本，只有精确marker在独立preview broker里运行；manager和broker双层拒绝其他slot。C bridge只消费受信会话产生的typed boot/lease hint，构造/控制面预开；JPEG生产路径保持原buffer。测试用的all-slot编译宏只存在于宿主回归构建，不进入任何目标包。它不是对恶意Root管理员的完整沙箱：能任意改程序/Root文件的管理员不属于此授权边界。

会话与四包事务共用lifecycle flock，Phase A信息也识别preview hint/socket；会话未关时不能迁移或回滚。普通生产native-adapters.json始终enabled:false/offline-only；session不能把它改为true。目标Linux策略/libcrypto/实际hint与生产者控制面重绑定仍需单独真机验收。

## Phase B目标控制面（target.4离线实现）

F3所述target.2/target.3历史缺口已由本轮host controller和固定target helper补齐离线实现：独立Start-PhaseB.command进入交互控制器，双端验签，当前操作者/设备/boot/nonce绑定、10–300秒会话、status/stop白名单和清理收据；Start-Camera.command仍只Phase A。实现与测试说明见release/PHASE_B_CONTROL_TEST_PLAN.md。

**尚未实机运行这个控制器。** 候选target.4仍test-only/defaultOFF/publishable:false；须DSH独立复核和用户另授权才能进入目标Phase B。真实USB gadget身份读取、Linux/libcrypto、生产者重绑定及双屏角标均为目标门限。不得手写hint、改native-adapters.json或以CLI/环境开关绕过签名交互流程；fixture/worker事件不是目标显示或性能证据。

## GUI renderer边界

`capability_renderer.py`将已批准`GuiPageBridge.snapshot()`转换成JSON display list基础类型；严格验证包/SHA/namespace object_id、generation/revision、页/控件上限。支持mount→CAS update→unmount，旧事件/跨包ID/额外native字段拒绝。它不导入OEM toolkit，不含原厂指针/回调、不访问文件/URL/shell。前后屏真实页面挂载、位置/方向/刷新率仍为target-gated，没有编造OEM ABI。

## 可复用构建与验证

项目长期Ed25519身份沿用，私钥仓外受限，不输出/复制。所有输出选新目录；实际工件以Codex evidence回执为准。

```sh
python3 tools/build.py --zig /path/to/zig --output dist/closeout-packages
python3 tools/compare-baseline.py release/native-sdk-baseline-0.5.2.json dist/closeout-packages
python3 tools/build-candidate.py --target-test --phase-b-preview --version 1.1.0-target.3 \
  --packages dist/closeout-packages --baseline release/native-sdk-baseline-0.5.2.json \
  --output dist/target-test/Action5-1.1.0-target.3 --zig /path/to/zig \
  --signing-private-key /outside-repo/release-private.pem --signing-public-key /outside-repo/release-public.pem \
  --signing-identity /outside-repo/identity.json --native-package /new-dir/sdk-example-preview-marker-0.1.0.tar.gz \
  --rollback-baseline dist/m6/Action5-1.0.0-rc.5 --rollback-public-key dist/m6/Action5-1.0.0-rc.5/release-public.pem
python3 tools/verify-candidate.py dist/target-test/Action5-1.1.0-target.3 --public-key release/keys/action5-release-ed25519-v1.pub.pem
```

## 离线/目标矩阵

| 项 | 本轮代码/fixture | 后续目标门限 |
| --- | --- | --- |
| /data容量与inode | 边界、pending/recovery、低空间不创建stage | 实验机真实余量/同机事务 |
| policy | 错签/缺签、普通/PhaseA冒充、多adapter、hardware/publishable拒绝 | 已签test-session由授权操作者安全stage |
| preview | 精确marker、boot/lease、默认OFF、非preview拒绝、关闭清理/维护锁 | Linux/libcrypto/前后屏角标/卸载/重绑/8ms/功耗 |
| renderer | 自有display list、revision/generation、对象限额/跨包拒绝 | OEM真正挂载/原厂控件保持/双屏刷新 |
| candidate | 新版本/32工件/Source重建/签名/旧回滚链/资源排除 | Lead审阅材料及独立授权PhaseB测试 |

不产出publishable:true或正式1.1.0。DeveloperID/公证/公开仓库/许可终审、release/PHASE_B_TEST_PLAN.md与知识库/发布说明由DSH/Lead负责；本轮不越区代写。实现说明和Codex回执提供后续合并材料，不能作为Phase B硬件通过。


## 本地收口结果

已生成test-only `dist/target-test/Action5-1.1.0-target.2`，项目长期Ed25519身份签名；Source冻结aa36333f4c88b8cc92a59f2d4b6c3347bc101f48。新cohort0.5.2、Bpolicy只preview/defaultOFF，生产policy仍false。32件/766项递归验签资源扫描通过，8基础+8B策略负向拒绝；SourceZip另目录四包复建相同，签名成品取消/banner/关闭策略展示与源码级完整回滚fixture通过，通用native browser回归通过。

主333发现/319通过/14既有便携runtime条件跳过，CLI34通过。132个历史工件/基线摘要不变。本轮仅离线，无任何相机连接/唤醒/写入，Phase B目标Linux、实际renderer、角标/预算/功耗尚未验。0.5.2不能继承0.5.1的Phase A硬件结果。后补实现说明不改已签Source冻结提交；Codex回执/HANDOFF放研究仓evidence，交DSH/Lead复核/合并发布材料。


## OFFLINE_CLOSEOUT_FIXES（2026-11-23）

F1：正式路径唯一由cohort_for(policy)校验并派生cohort；确认词由confirmation_for(cohort)派生。device/receipt/operator_flow/phase_a_request都要求显式cohort，无0.5.1兜底。target.1兼容映射仅用于明确的旧target.1策略，保持0.5.1；target.2/target.3使用显式0.5.2。新增两代确认/收据和三代HTTP迁移/回退fixture。

F2：真实小型support/request/archive测试覆盖实际估算、2MiB margin、恰好required成功/少1字节失败；fail-closed/pending优先/无自动清理不变。F3缺口如上，不在本轮填入控制器。代码变化生成新target.3/新Source冻结；四包载荷不变仍0.5.2。成品验签/Source复建结果见Codex独立回执，target.2不改写、不重签、不重新打开其SourceZip。


## Phase B控制面离线实现（2026-11-23）

控制面代码进入独立target.4，Foundation四包仍0.5.2原字节，不覆盖target.3。host先验证独立公钥与候选，完成精确确认后传不可变材料，重查boot/新鲜度，再一次写入operator/request启动固定helper。helper用Foundation pinned key复验、nonce墓碑防重放，保持生产policy和regular ledger字节静止；退出核对自有stage/hint/socket/worker清理。旧0.5.2关闭函数的异常早退由helper逐资源回收兜底，任何异常仍报告失败，不据此扩大Root沙箱承诺。完整结果以本轮Codex evidence和DSH复核为准。
