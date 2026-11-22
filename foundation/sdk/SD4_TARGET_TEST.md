# SD4 真机目标测试合同（Target Test）

> 状态：待 Codex 实施。起点 `0437296`（SD4 离线 + 1.1.0-rc.1 候选）。本轮不操作实验机，不修改已签 rc.1。
> 目标：生成一个**明确 test-only、不可公开发布**的候选/启动入口，用于在实验机上进行 0.5.1 四包迁移与回滚；第一轮 native adapters 必须保持关闭。

## 1. 为什么需要单独候选

当前 `Action5-1.1.0-rc.1` 的 `Start-Camera.command` 主动退出，`activation_policy` 为：

```json
{"target_adapters":"disabled","hardware_acceptance":"not-performed","default_launcher":"offline-preview"}
```

这是正确的安全默认。真机测试不能直接改已签 ZIP，也不能把 `hardware_acceptance` 偷偷改成“通过”。需要一个新的 **target-test** 构建模式，用独立版本/渠道/清单表达“只供授权实验机测试”。

## 2. 构建模式

新增 `tools/build-candidate.py --target-test`（名称可调整），要求：

- 输出目录拒绝覆盖；建议版本 `1.1.0-target.1`（或经批准格式），不得与 rc.1 混用。
- `release.json` 增加明确字段：
  ```json
  "channel": "local-target-test",
  "publishable": false,
  "activation_policy": {
    "target_adapters": "disabled",
    "hardware_acceptance": "not-performed",
    "default_launcher": "target-test-offline-first"
  },
  "target_test": {
    "phase": "A-four-package-migration",
    "adapters": "disabled",
    "requires_operator_confirmation": true,
    "hardware_validated": false
  }
  ```
  `activation_policy.target_adapters` 第一轮必须仍是 `disabled`；不允许用 test-only 名义打开 adapter。
- 候选仍用项目长期 Ed25519 身份签名；明确“签名只证明来源/完整性，不代表硬件验收或发布许可”。
- `verify-candidate.py` 增加 target-test 校验分支：拒绝 `publishable:false` 缺失、拒绝 adapters 非 disabled、拒绝 hardware_validated 为 true、拒绝复用正式 rc 的 channel。
- 源码快照、32 件工件清单、回滚方案、SourceZip、负向检查沿用现有正式流程。

## 3. 启动入口

`Start-Camera.command` 不是直接放开；target-test 版本可以：

1. 先打开 **离线预览**；
2. 让操作者显式确认“实验机、已备份、允许写入四包 0.5.1、adapters disabled”；
3. 要求输入机身八位标识并显示目标设备信息；
4. 只有确认后才进入相机模式；任何参数缺失/取消都退出，不写入。
5. 屏幕/终端显示不可忽略的 `TARGET TEST / NOT FOR PUBLICATION` 标识。

不得把该入口加入正式候选或未来公开发布包；`Start-Offline.command` 默认仍可用。

## 4. 第一轮真机迁移（Phase A）

授权后由操作者与 DSH 执行，Codex 不代操作设备。前置：

- 确认是实验机；绝不碰 stock/reference/手头首发机；
- 当前 Root ADB 正常、四包 0.4/rc.5 健康、相机空闲、双屏亮；
- 备份当前四包文件/版本、Workbench 状态、LUT 目录、设置和媒体索引；记录 rollback 锚点；
- 设备电量/散热/充电状态正常；不为补日志强行唤错误状态的设备；
- 关闭所有 native/SDK 调用与安装；不跑 EDL，不写 GPT/boot/system。

步骤：

1. 用 target-test 候选的 Workbench 连接实验机，确认版本/身份，先看计划，不直接应用。
2. 安装四包 **0.5.1**（Foundation/a5CLI/photo-enhance/devtools-ui），adapters 仍 OFF。
3. 验证：
   - 启动/双屏/GUI；
   - 普通照片、LUT、2x/裁切、JPEG+RAW；
   - 录像启停与普通关机/充电启动；
   - 四包版本、健康/回执、LUT/设置/媒体未变。
4. 执行 `Action5-rollback-1.1.0-rc.1.zip` 的 0.4 恢复（或 target-test 回滚包），验证四包/数据回到锚点。
5. 任何异常立即停；不重试未确认提交的事务，不盲目重复安装。

## 5. Phase B：adapter 启用（Phase A 通过后另批）

Phase A 全绿后，才另做一份 **target-test-adapter** 候选/策略：

- 先只开 `preview-frame`，用 `example-preview-marker` 验证显示副本角标；
- 再开 `jpeg-return`，验证照片路径与原厂回退；
- GUI 页面模型必须等 renderer 真正接入后再测；
- 每开一个开关都必须有单独 signed policy、关闭开关即回退、卸载/rebuild 验证；
- 目标 Linux seccomp/libcrypto、1ms/8ms 预算、功耗/热/开关机/充电必须单独记录；
- 真实 native camera 入口在 Phase B 结束前仍不默认启用。

## 6. 代码/测试交付

- builder target-test 模式与校验；
- `tests/test_target_candidate.py` 或等价：拒绝缺少 test 标记、拒绝 adapters enabled、拒绝 publishable、拒绝 hardware_validated=true；`Start-Camera` 无确认时退出；
- 候选验证/回滚/源码快照测试；不连接设备；
- 文档：`foundation/sdk/SD4_TARGET_TEST.md`、`release/TARGET_TEST_PLAN.md`、`ROLLBACK_PLAN` 增补；
- 交付回执写清：test-only 标识、版本、签名身份、未验项、如何回滚。

## 7. 明确不做

- 不在 Codex 侧跑真机、ADB、EDL、拍照、安装；
- 不打开 native adapters 做第一轮迁移；
- 不把 target-test 候选当公开发布物；
- 不修改已签 rc.1/旧 rc.5/rc.6；
- 不做 Developer ID 签名/公证（本地测试可另行讨论，但不属于本任务）；
- 不在 stock/reference 机上做任何写操作。

## 8. 验收

```sh
A5_ZIG=/path/to/zig python3 -B -m unittest discover -s tests
python3 -B -m unittest discover -s capabilities/a5CLI
python3 tools/verify-candidate.py <target-test-output> --public-key release/keys/action5-release-ed25519-v1.pub.pem
```

真机 Phase A 需要用户明确授权后另行执行；通过目标候选/测试/回滚验收后，才讨论 Phase B。


## 9. 实施状态（2026-11-22）

已实现独立target-test构建模式、根/Workbench配置/默认包marker三处签名绑定、离线优先操作确认入口及PhaseA服务端限制。目标版本1.1.0-target.1；四包仍为0.5.1原字节，adapters disabled、hardware_validated:false、publishable:false，不修改rc.1。入口/HTTP用stub和fixture测试，无真实设备操作。[操作者计划](../../release/TARGET_TEST_PLAN.md)。成品签名/源码快照/回滚与最终测试计数以研究仓target-test回执为准，不能据此开始真机PhaseA。

最终候选已生成1.1.0-target.1，Source240233a，32件/706项验签扫描，8普通+7策略负向拒绝；主296通过14条件跳过/CLI34。成品标识/取消、Source复建和源码级回滚均为离线证据，不改变hardware_validated:false。后补状态不覆盖已签源码快照。
