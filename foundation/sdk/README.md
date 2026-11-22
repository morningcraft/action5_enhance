# Action 5 二次开发 SDK

SD4离线实现与真实目标门限见[适配器/页面模型合同](SD4_OFFLINE.md)。当前源码四包0.5.1，包/清单采用项目长期签名；旧日常四包/候选不改写，真机入口仍关闭。

当前已实现的稳定接入面是 `a5-sdk-tool/v1`（显式运行的 Python 工具）。目标 profile 为 `ac204-b4deabe-5.15.123-ab602`，新打包工具显式声明 Foundation `>=0.4.2,<0.6.0`；旧归档 `<0.5.0` 上界仍严格执行，升级前须卸载或重打包。example-health 源示例已升为 0.2.0。

`a5-capability-sdk/v1` 是后续的受控 native slot 接口。SD1 已提供 ABI/模板；SD2 已提供签名加载、隔离 worker、manifest 校验、状态/日志、预算/熔断及 C 转发的离线实现。见 [运行时与接续约定](NATIVE_RUNTIME.md)。SD3 已提供新四包0.5.0、独立native账本、签名/信任锚事务和Workbench离线流程；真实相机入口仍受控，实际管线/取景示例验收属于SD4。现有日常0.4四包与冻结候选未升级。

## 开发一个工具

1. 复制 [example-health](../../examples/example-health/README.md) 到自己的目录，给新工具取 `sdk-` 开头的名称。示例预留 `example-health`。
2. 在 `capability.json` 声明 ID、版本、API 和固定入口 `main.py`。入口接收 `--root`，输出小于 16 KiB 的 JSON。工具包另外带上本仓的 `a5_sdk.py`。
3. 对于健康检查调用 `foundation_health(root)`。返回已安装版本、运行期版本一致性、profile 和 `ready`，schema 为 `a5-sdk-health/v1`。
4. 用开发者自持的 Ed25519 密钥签名，并通过独立渠道核对公钥。示例验收只使用临时签名密钥。

```sh
tools/a5ext pack examples/example-health --output example-health.tar.gz
tools/a5ext validate example-health.tar.gz
tools/a5ext sign example-health.tar.gz --private-key developer-private.pem --output example-health.sig
tools/a5ext verify example-health.tar.gz --public-key developer-public.pem --signature example-health.sig
tools/a5ext plan example-health.tar.gz --public-key developer-public.pem --signature example-health.sig
```

## 本地和真机

先构建四包并创建隔离设备。此脚本从仓内启动，临时目录由开发者保管。

```sh
python3 tools/build.py --zig zig --output dist/sdk-local-baseline
scratch=$(mktemp -d)
python3 tools/lifecycle.py --fixture "$scratch/device" init
python3 tools/lifecycle.py --fixture "$scratch/device" install dist/sdk-local-baseline/*.tar.gz
tools/a5ext import-test example-health.tar.gz --public-key developer-public.pem \
  --signature example-health.sig --fixture "$scratch/device"
```

`import-test` 用真实归档执行安装、显式运行和卸载，并回读 Foundation 状态。在兼容且已经具备 Root ADB 的设备上，`install` 使用 `--camera` 和明确的八位机身标识。随后用同一目标执行 `status`、`run`、`uninstall`。如果 ADB 中断，用 `status` 检查该次状态，再调用 `recover` 处理确有的挂起事务。

## 文件与运行约定

| 内容 | 所属目录 |
| --- | --- |
| 日常四包的启用清单 | `/data/local/a5-2x/active-packages.json` |
| Foundation 已发布运行事实 | `/run/a5-2x/foundation-status.json` |
| SDK 工具的代码与安装记录 | `/data/local/a5-2x/sdk/<id>/` |
| SDK 工具的最近运行回执 | `/run/a5-2x/sdk/<id>/last-result.json` |

工具安装与卸载沿用逐文件所有权、读回和事务日志。工具入口只在 `run` 时执行，正常安装不会停启相机服务，也不会写四包清单。卸载移除主动安装的代码和注册，最近运行回执是易失的。

原生日常模块的加载和次序由 Foundation 已登记的实现控制。原厂私有回调、硬编码偏移、拍摄状态 IPC 和媒体缓存内部格式视为实现细节。受控 native slot 的 ABI 在 [include/a5_capability.h](include/a5_capability.h)，模板在 [templates/native-capability](templates/native-capability/README.md)，完整实施顺序见 [PLAN.md](PLAN.md)。Workbench 已支持 native 签名导入、计划、应用和只读 SDK 状态/日志。任意新 hook、任意 `LD_PRELOAD` 均不开放。开发者签名表示操作者信任该代码，签名校验本身不提供进程隔离。通过本地已授权连接显式执行的工具拥有相应用户权限。

[SDK 入口](../../tools/a5ext) · [设备保护](../../knowledge/SAFETY.md) · [示例](../../examples/example-health/README.md)
