# Workbench 图文教程验证记录 · 2026-12-20 round 8（macOS 启动前置 USB 步骤修正）

## 用户反馈与真实交互

- 用户指出 macOS Workbench 启动前会先做 USB 相机发现：没连 Action 5 Pro 时不会进入主界面，而是循环弹「请用 USB 连接 Action 5 Pro 后重试」。原教程没让 macOS 用户先用普通 USB 连上相机，顺序不对。
- 核对源码：workbench/macos/Sources/AppDelegate.swift 的 handleCameras 在 CameraDiscovery.serials 为空时只显示“请用 USB 连接 Action 5 Pro 后重试”（重试/退出）；找到唯一相机后才 ensureAdbEnvironment()，这时才可能弹「检测到其他 ADB 服务」。顺序与用户描述一致；只改教程，不改 macOS 逻辑。

## 教程改动（macOS）

- 新增第 0 步「先接普通 USB，再打开 macOS Workbench」：相机开机 → 普通 USB-C 线接 Mac → 打开 Workbench。
- 如图弹出「请用 USB 连接 Action 5 Pro 后重试」：接好线/确认开机后点蓝色「重试」；没有连相机时 Workbench 不会打开。
- 识别后如弹「检测到其他 ADB 服务」：点「结束并重启内置 ADB」。
- **看到 Workbench 页面后，保持 App 开着，拔掉普通 USB 线**，接着做第 1 步（关机→取下电池→按住深刷线按钮→插相机→等 9008）。第 1 步第一项也改为「拔掉普通 USB 线，关机，再取下相机电池」。
- 导航新增「0 打开 Workbench」；FAQ 新增「macOS：打开时弹出请用 USB...后重试」，并更新 ADB 弹窗 FAQ 表明顺序。Meta 描述同步。
- 新用用户 20:48 截图：macos-usb-required-dialog.png（520×642，黄框标出重试按钮，50%宽=260）；用它替换旧的单独 ADB prompt 位置，ADB 截图仍在同一步。
- 其它此前内容（电池取下/装回、QUSB 授权、50%原图尺寸、自包含清理、FactoryMode 说明）未回退。

## 本地 / 公网验证（1440×900）

- macOS 含第0步；可见 shot 从 14→15；新弹窗 alertW=260；可见文本包含「先接普通 USB，再打开 macOS Workbench」「请用 USB 连接 Action 5 Pro 后重试」「检测到其他 ADB 服务」；导航有「0 打开 Workbench」。
- 全图片加载：broken 0，console errors 0；lightbox 可开可关；mobile 390 scrollWidth=390。
- 公网 200；style.css?v=8；同样通过；a[href$=".md"]=0。
- 早前测得的 Android 22 shot、尺寸 600 最大宽、70vh 上限等仍保持一致（本轮仅 macOS 开头变更）。
- 文件 40（assets 35 + index/style/zoom/README/PHOTO），R2 40文件 + 目录 index = 41 对象；无 stale extra。



## round 9：手机端/深刷线/回原厂文字小修（2026-12-20 21:04）

- 深刷线步骤：看到 9008/EDL 已连接后新增醒目提醒「就可以松开按钮了，后面都不需要一直按着按钮」（macOS/Android 各一处）。
- 删除两处「注意：相机有没有显示 FactoryMode 不能用来判断 Root」段落和 FactoryMode FAQ；包的功能卡保持原描述（含开关说明）。
- macOS 第 0 步加提示：相机已开机但一直找不到相机 → 重新插拔 USB 数据线再点「重试」；FAQ 同步。
- Android QUSB：改为「会连续出现两次 USB 授权弹窗，两次都点确定；复选框不用勾，勾了也没关系」。两个图题改成第一次/第二次。
- 手机正在充电：改为 C-to-C 主从握手有随机性；显示正在快充/正在充电时先别换线别换方向，拔插重试，约 50% 一次，通常 10 次内成功；仍不行才检查线/换方向/换线。
- 新增「想完全回到原厂状态？」：确认只做相机「恢复出厂设置」不够，要先用 Workbench「设备状态 → 更多操作 → 恢复原厂或回滚本次准备」恢复 ABL/devinfo，再到 Action 设置 → 恢复出厂设置清数据。并修改“不要乱点”文案。
- 版本 ?v=9；Cloudflare 40文件+index=41对象；本地+公网 200，Android 22 shot、mac 15 shot，图片 broken0/errs0，mobile 390，无 md 链接。


## round 10：回原厂入口移到 footer 前 + 全站 WebP 压缩（2026-12-20 21:12）

- 修回原厂可见性：把 restore-stock 从 footer 后面移到 troubleshoot 之后、footer 之前；hero 顶部导航与 macOS/Android 两个 route-nav 都加了「回原厂」锚点。DOM: parent=MAIN, next=page-footer, 两系统 restoreVisible=true / navLink=true / topLink=true，sectionIndex=7。
- 全站 34 张截图/实拍转 WebP（q80, method 6）；icon-96.png 保留。HTML/CSS/JS 引用和 README/PHOTO_SHOTS 路径同步为 .webp；旧 PNG/JPG 文件删掉，?v=10。
- 压缩：assets 6,791,964 → 1,773,982 bytes（约 74% 下降），tutorial 整目录 6.7MB → 1.9MB。全部传输（解析 static + assets）本地 Playwright transferKB 1781；公网 1758。
- 验证：Android 22 shot、Mac 15 shot；图片 all loaded/broken0/errs0；mobile 390 无溢出；所有 34 webp 引用有效、无 unused/missing、无重复 id；live style.css?v=10。
- 第一次 upload 遇临时 SSL EOF；重试成功；公网第一次连接被关闭，curl 200 后 Playwright 通过。
