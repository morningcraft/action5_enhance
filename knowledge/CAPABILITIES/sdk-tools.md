# 显式运行的工具SDK

<!-- REVIEWED-BY-CODEX: 2026-11-20 -->

**结论与证据等级**　`源码/离线/同机`：当前已实现`a5-sdk-tool/v1`和example-health闭环。它不是原生进程内插件框架；`a5-capability-sdk/v1`已完成SD1/SD2及SD3独立账本/事务/Workbench的离线实现；真实相机入口和原厂管线仍未验。

## 1. 源码与包schema

开发目录的capability.json只接受id、version、api、entry四个字段；api固定`a5-sdk-tool/v1`，entry固定`main.py`。id为保留的example-health或合法`sdk-`名称，最多48字符。

pack生成的安装manifest为schema1、protocol2、kind=sdk-tool，另含api/id/version/profile/entry/requires/files；新归档显式依赖Foundation >=0.4.2,<0.6.0，example-health源示例升0.2.0；旧归档仍按自己的<0.5.0上界拒绝0.5，四包升级前须卸载/重打包。它与四包schema2清单不同，不能混作第五个常驻能力包。

当前包只装`main.py`与构建工具带入的规范`a5_sdk.py`，每件为普通文件、mode0644、非空且不超过256KiB。加载时校验归档成员、大小、精确manifest/摘要与Python语法，不在validate/install时执行入口。

## 2. 开发到运行

```sh
tools/a5ext pack examples/example-health --output example-health.tar.gz
tools/a5ext validate example-health.tar.gz
tools/a5ext sign example-health.tar.gz --private-key developer-private.pem --output example-health.sig
tools/a5ext verify example-health.tar.gz --public-key developer-public.pem --signature example-health.sig
tools/a5ext plan example-health.tar.gz --public-key developer-public.pem --signature example-health.sig
```

私钥由开发者持有，公钥通过操作者确认的渠道核对；签名校验绑定实际归档字节，不以文件名推断可信。

| 阶段 | 实际行为 |
| --- | --- |
| pack/validate | 确定性打包、白名单/摘要/语法检查 |
| sign/verify/plan | Ed25519签名、指定公钥验证、展示将装文件和约束 |
| import-test | 在明确fixture内安装、显式运行、卸载并核对Foundation |
| install/status | 已Root兼容设备或fixture上登记代码及installed.json；不重启相机 |
| run | 单独显式执行main.py并传入--root，返回JSON |
| uninstall/recover | 删除该工具拥有的文件/注册，或处理该工具挂起journal |

目标必须明确使用`--fixture`或`--camera`。已Root设备上的写入通过独立SDK stage/事务回执执行；断线先查status和pending，不把重复install当recover。

## 3. 命名空间与事务

代码/安装记录位于`/data/local/a5-2x/sdk/<id>/`；运行回执位于`/run/a5-2x/sdk/<id>/last-result.json`。journal在独立SDK目录，以工具id分组，不改四包active-packages.json。

SDKDevice用基础事务引擎核对工具路径、mode与旧文件pin。安装前Foundation健康必须ready，事务前后健康事实一致；同版本不同内容拒绝覆盖。正常安装/卸载不执行工具，不触发相机服务停启。

installed.json保存工具manifest与注册，mode0600；run会再次核对已装文件。卸载不承诺删除用户自行产生的任意数据；最近运行回执在/run是易失状态。

## 4. API及运行限制

`foundation_health(root)`读取已装和运行期profile/协议/包版本，返回`a5-sdk-health/v1`。它是已发布健康快照的一致性检查，不主动拍照，不证明每个GUI/像素管线实时健康。

入口以隔离Python导入参数启动，执行超时5秒；输出需为可解析JSON，编码后的结果不超过16KiB，才写last-result。此大小检查不等于对任意工具提供了完整CPU/内存/输出沙箱。

路径白名单管的是安装阶段。显式run的代码具有操作者相应权限；Root签名工具仍可能产生Root副作用。签名表示信任来源，不表示行为被进程隔离或已获当前任务授权。

## 5. 与native slots计划的关系

五类受控插槽已有SD1 ABI与SD2签名加载/隔离worker、manifest校验、状态/日志、预算/熔断和C转发的离线实现。SD3已提供新四包0.5.0、独立native账本、公钥/签名事务与Workbench安装/回退/卸载/恢复和状态/日志；fixture可运行真实宿主worker。0.4和真实camera native入口仍拒绝。实际管线适配器、GUI页面模型和SD4取景示例尚待；目标Linux策略/libcrypto和实帧性能没有实机证据。详见[运行时合同](../../foundation/sdk/NATIVE_RUNTIME.md)。

现有四包内部的LD_PRELOAD、原厂偏移和JPEG packet不作为社区稳定SDK开放。工具包不能通过增加manifest字段取得任意hook或自定义systemd入口；Workbench图形化SDK导入亦未由本版本工具CLI验收覆盖。

## 6. 证据

`离线`：pack/签名/fixture安装与恢复用例。`同机`：E06中example-health安装→显式运行ready=true→卸载，四包/服务代次与原资源保持；该结果不证明未来native slot已实现，也不等于任意第三方工具安全。

[SDK使用](../../foundation/sdk/README.md) · [打包schema](../../foundation/sdk/manifest.py) · [事务/运行](../../foundation/sdk/sdk_device.py) · [健康API](../../foundation/sdk/a5_sdk.py)

[a5ext](../../tools/a5ext) · [示例](../../examples/example-health/README.md) · [native计划](../../foundation/sdk/PLAN.md) · [离线用例](../../tests/test_sdk.py) · [证据](../EVIDENCE/README.md)


## SD4离线补充（2026-11-22）

当前源码四包0.5.1，预备Workbench1.1.0-rc.1项目签名候选。已有JPEG/显示copy边界适配（默认OFF）、可选GUI JSON模型桥/20ms事件与generation隔离、typed a5CLI定向命令及preview-marker基础；原ABI1不变。尚未做目标Linux/原厂GUI renderer/实际角标与影像预算验收。见[SD4接口](../../foundation/sdk/SD4_OFFLINE.md)、[签名身份](../../release/SIGNING.md)、[回滚方案](../../release/ROLLBACK_PLAN.md)。本轮不升级实验机、不发布。
