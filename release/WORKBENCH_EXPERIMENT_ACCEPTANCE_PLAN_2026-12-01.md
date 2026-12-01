# Workbench 实验机安全验收计划（2026-12-01）

对象：实验机 `0799FF23`  
目的：先补完“可恢复性”闭环，再上日用机/Android。  
当前状态：Root，`mp_state=engineering`，四包已安装（Foundation 0.4.2 / a5CLI 0.4.0 / photo-enhance 0.4.1 / devtools-ui 0.4.0）；当前 Workbench 会话 `prepare-20261201-143050`，`restore.available=true`。

## 0. 原则

- 只动实验机，不碰日用机 `A535E1B8`
- 默认不写 userdata
- 每一步先读状态，再写
- 失败立即停，不重复提交
- 先卸载扩展包，再恢复原厂 ABL/devinfo，才能回到“未解锁未 Root 且无扩展”的状态
- 所有回执/session/截图留档

## 1. 开始前备份

1. 复制 Workbench session：

```text
/Users/raven/Library/Application Support/Action5 Workbench/Prep/sessions/prepare-20261201-143050
```

到相机外备份目录，至少保留两份。

2. 记录当前：
- `adb devices`
- `prepare-state.json`
- 已安装包版本
- 当前 session SHA/路径

3. 确认没有别的写入/安装正在进行。

## 2. 测试 A：能力包安装/卸载/回退

目的：验证当前 Workbench 的真实包生命周期、进度卡、重启等待。

### A1 卸载一个可选包

1. 打开 Workbench → `扩展包`
2. 勾选 `照片强化`
3. 点 `检查卸载方案`
4. 核对方案后确认
5. 观察：
   - 进度卡出现
   - 显示“相机正在重启”
   - 页面自动等待
   - 相机重连后显示完成
6. 确认 `照片强化` 已卸载

### A2 重新安装

1. 勾选 `照片强化`
2. `检查安装方案` → 确认
3. 观察进度/重启/重连
4. 确认恢复到当前 bundle 的已安装版本（photo-enhance 0.4.1）

### A3 回退（如果当前历史可用）

1. 选中 `照片强化`
2. `检查回退方案`
3. 如可用，确认并等待；如提示无历史，记录边界，不强行
4. 回退后确认版本/状态

### A4 工程界面开关

1. 勾选/取消 `工程界面`
2. 确认开关生效
3. 记录是否需要重启

### A5 清空扩展包，准备 stock

按依赖顺序卸载：

1. `照片强化`、`工程界面`
2. `Foundation`、`a5CLI`
3. 确认包列表无 `已安装`
4. 确认 `/data` 不再有扩展 drop-in 的启动依赖（可在诊断里看）

> 若卸载失败，停止 stock 恢复，不要带着扩展 drop-in 做原厂恢复。

## 3. 测试 B：会话回滚到原厂

目的：验证 Workbench **会话回滚**真实可用，并确认相机回到未解锁未 Root。

1. 切到 `刷机与解锁`
2. 展开 `更多操作`
3. 恢复类型选 `会话回滚`
4. **不要**勾选 `恢复 userdata 备份`
5. 点 `生成恢复计划（不写入）`
6. 核对计划：
   - ABL a/b
   - devinfo
   - 不含 userdata
7. 进入 9008：
   - 拔电池
   - 等待完全断电
   - 深刷线连接
   - 按住深刷键/进入 9008
   - 页面识别 9008 SN
8. 点 `确认执行恢复`
9. 不要拔线、不要重复点击
10. 等待完成和重启

### B1 原厂校验

- 相机正常开机
- USB 变为普通 DJI 设备
- `adb devices` 无设备
- Workbench 不再显示 Root
- EDL 回读：
  - ABL a/b = 原厂备份 hash
  - devinfo = 原始锁定 hash
- userdata 未变（媒体/设置保留）

## 4. 测试 C：再次 stock → Root

目的：证明回滚后可重复解锁，不是一次性状态。

1. 再次进入 9008（拔电池/深刷）
2. Workbench 识别 9008 SN
3. 点 `备份并解锁相机`
4. 确认
5. 等待启动验收
6. 冷启动一次
7. 校验：
   - `uid=0(root)`
   - `mp_state=engineering`
   - `androidboot.secure_debug=1`
   - 四服务 active
   - Workbench Root 状态

## 5. 测试 D：最终决定状态

- 如果接下来马上做 Android：实验机可保持 stock，或再次 Root 用于测试。
- 如果暂时不做 Android：保持 Root 或回 stock 均可，但必须保留 session 备份。
- 不写日用机。

## 6. 停止条件

立即停止，不继续写入：

- 9008 无法识别
- Firehose 超时/Sahara error
- 恢复计划 hash 与备份不一致
- 写入回执不完整
- 重启后卡 logo / 无 USB
- 扩展卸载失败
- 任何不确定状态

停止后：
- 不重复提交
- 保留 session/日志
- 重新拔电池、重进 9008 或恢复

## 7. 验收产物

- 实验机 session 副本
- 恢复计划 JSON
- 写入/恢复回执
- stock hash 回读
- 二次 Root boot receipt
- 页面截图
- 每一步的 Workbench URL/时间
- 失败也写台账

## 8. 当前测试入口

Workbench 当前地址（若服务重启会变化）：

**http://127.0.0.1:54430/**

测试前确认 camera 仍是 `0799FF23`，不要选错机器。
