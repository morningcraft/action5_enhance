import AppKit
import WebKit

/// Application shell: owns the window, the WKWebView, the backend process and
/// the shared (menu driven) lifecycle.
final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    let options: LaunchOptions
    let resourceRoot: URL
    let appSupport: URL
    let version: String
    let label: String

    private(set) var server: WorkbenchServer?
    private var window: NSWindow?
    private var webView: WKWebView?
    private var lastCameraSerial: String?
    private var smokeRunner: SmokeRunner?
    private var smokeWebviewCompletion: ((Bool, String?, Bool) -> Void)?
    private var smokeWebviewError: String?
    private var smokeTempDir: URL?
    private var shuttingDown = false
    private var shutdownFinished = false
    private(set) var shutdownClean = true
    private var shutdownLineEmitted = false

    init(options: LaunchOptions) {
        self.options = options
        let bundle = Bundle.main
        if let resources = bundle.resourceURL {
            self.resourceRoot = resources.appendingPathComponent("Action5-Workbench")
        } else {
            let executable = URL(fileURLWithPath: CommandLine.arguments[0]).resolvingSymlinksInPath()
            self.resourceRoot = executable
                .deletingLastPathComponent()
                .deletingLastPathComponent()
                .appendingPathComponent("Resources/Action5-Workbench")
        }
        self.appSupport = FileManager.default
            .urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Action5 Workbench", isDirectory: true)
        let shortVersion = bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String
        self.version = shortVersion ?? "2026-12-01"
        self.label = "\(self.version) macOS"
        super.init()
    }

    // MARK: - Launch

    func applicationDidFinishLaunching(_ notification: Notification) {
        installMenu()
        if options.smokeMode {
            let runner = SmokeRunner(app: self, options: options)
            smokeRunner = runner
            runner.run()
        } else {
            beginInteractive()
        }
    }

    func beginInteractive() {
        dispatchCameras()
    }

    private func dispatchCameras() {
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self else { return }
            let serials = CameraDiscovery.serials(override: self.options.cameraOverride)
            DispatchQueue.main.async { self.handleCameras(serials) }
        }
    }

    private func handleCameras(_ serials: [String]) {
        if serials.isEmpty {
            let choice = showAlert(
                title: "请用 USB 连接 Action 5 Pro 后重试",
                message: "没有在 USB 设备中检测到 Action 5 Pro。\n\n"
                    + "请确认相机已开机，并用 USB 线连接到这台 Mac；连接后点“重试”。\n"
                    + "也可以在启动前设置环境变量 A5_CAMERA=八位机身标识 覆盖自动发现。",
                buttons: ["重试", "退出"]
            )
            if choice == 0 {
                dispatchCameras()
            } else {
                NSApp.terminate(nil)
            }
            return
        }
        if serials.count == 1 {
            startServer(camera: serials[0])
            return
        }
        let choice = showAlert(
            title: "检测到多台 Action 5 Pro",
            message: "请选择要连接的工作台相机：" + serials.joined(separator: "、"),
            buttons: serials + ["退出"]
        )
        if choice < serials.count {
            startServer(camera: serials[choice])
        } else {
            NSApp.terminate(nil)
        }
    }

    private func startServer(camera: String) {
        if !options.smokeMode, !ensureAdbEnvironment() {
            NSApp.terminate(nil)
            return
        }
        lastCameraSerial = camera
        let server = makeServer()
        self.server = server
        server.start(fixture: nil, camera: camera) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let ready):
                self.showWindow(ready: ready)
            case .failure(let error):
                self.presentServerFailure(message: error.description)
            }
        }
    }

    /// Host ADB preflight: a stale/third-party adb server on 5037 makes the
    /// backend fail with "ADB native USB backend is required".  Show what is
    /// running and let the user terminate it, then restart the bundled adb.
    private func ensureAdbEnvironment() -> Bool {
        let diagnosis = AdbEnvironment.inspect(resourceRoot: resourceRoot)
        guard diagnosis.needsFix else { return true }
        let choice = showAlert(
            title: "检测到其他 ADB 服务",
            message: "工作台需要内置 adb 的 NATIVE USB backend。当前检测到：\n\n"
                + diagnosis.summary
                + "\n\n结束其他 ADB 服务并重启内置 adb 吗？（可能影响正在使用 adb 的其他应用）",
            buttons: ["结束并重启内置 ADB", "继续（可能连接失败）", "退出"]
        )
        switch choice {
        case 0:
            let (ok, detail) = AdbEnvironment.fix(resourceRoot: resourceRoot)
            if ok { return true }
            let retry = showAlert(
                title: "ADB 修复未完成",
                message: "结束后仍然检测到异常：\n\n" + detail,
                buttons: ["重试", "退出"]
            )
            return retry == 0 ? ensureAdbEnvironment() : false
        case 1:
            return true
        default:
            return false
        }
    }

    /// Adopt a server started by the smoke runner so the normal termination
    /// path also owns its shutdown.
    func adoptServerForSmoke(_ server: WorkbenchServer?) {
        guard let server else { return }
        self.server = server
    }

    private func makeServer() -> WorkbenchServer {
        let server = WorkbenchServer(
            resourceRoot: resourceRoot,
            appSupport: appSupport,
            version: version,
            label: label
        )
        server.onUnexpectedExit = { [weak self] summary in
            guard let self, !self.options.smokeMode, !self.shuttingDown else { return }
            let choice = self.showAlert(
                title: "本地服务已退出",
                message: "工作台后端已经停止。\n\n" + summary,
                buttons: ["重试", "退出"]
            )
            if choice == 0, let serial = self.lastCameraSerial {
                self.startServer(camera: serial)
            } else {
                NSApp.terminate(nil)
            }
        }
        return server
    }

    private func presentServerFailure(message: String) {
        guard !options.smokeMode else { return }
        let choice = showAlert(
            title: "工作台未能启动",
            message: "本地服务没有正常启动。\n\n" + message,
            buttons: ["重试", "退出"]
        )
        if choice == 0, let serial = lastCameraSerial {
            startServer(camera: serial)
        } else {
            NSApp.terminate(nil)
        }
    }

    // MARK: - Window

    private func makeWindow() -> NSWindow {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default()
        let webView = WKWebView(frame: .zero, configuration: configuration)
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsMagnification = true

        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1180, height: 800),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "Action 5 Workbench"
        window.minSize = NSSize(width: 900, height: 640)
        window.contentView = webView
        window.isReleasedWhenClosed = false
        window.center()
        self.window = window
        self.webView = webView
        return window
    }

    private func showWindow(ready: WorkbenchServer.Ready) {
        let window = self.window ?? makeWindow()
        if #available(macOS 11.0, *) {
            window.subtitle = label
        }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        webView?.load(URLRequest(url: ready.baseURL))
    }

    // MARK: - Menu

    private func installMenu() {
        let mainMenu = NSMenu()

        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu(title: "Action 5 Workbench")
        appMenuItem.submenu = appMenu
        appMenu.addItem(withTitle: "关于 Action 5 Workbench", action: #selector(showAbout), keyEquivalent: "")
            .target = self
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "隐藏 Action 5 Workbench", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        let hideOthers = appMenu.addItem(
            withTitle: "隐藏其他",
            action: #selector(NSApplication.hideOtherApplications(_:)),
            keyEquivalent: "h"
        )
        hideOthers.keyEquivalentModifierMask = [.command, .option]
        appMenu.addItem(withTitle: "显示全部", action: #selector(NSApplication.unhideAllApplications(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "退出 Action 5 Workbench", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")

        let viewMenuItem = NSMenuItem()
        mainMenu.addItem(viewMenuItem)
        let viewMenu = NSMenu(title: "显示")
        viewMenuItem.submenu = viewMenu
        viewMenu.addItem(withTitle: "重新载入", action: #selector(reloadPage), keyEquivalent: "r").target = self
        let browserItem = viewMenu.addItem(withTitle: "在浏览器中打开", action: #selector(openInBrowser), keyEquivalent: "o")
        browserItem.keyEquivalentModifierMask = [.command, .shift]
        browserItem.target = self

        let windowMenuItem = NSMenuItem()
        mainMenu.addItem(windowMenuItem)
        let windowMenu = NSMenu(title: "窗口")
        windowMenuItem.submenu = windowMenu
        windowMenu.addItem(withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windowMenu.addItem(withTitle: "缩放", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        windowMenu.addItem(.separator())
        windowMenu.addItem(withTitle: "前置全部窗口", action: #selector(NSApplication.arrangeInFront(_:)), keyEquivalent: "")
        NSApp.windowsMenu = windowMenu

        NSApp.mainMenu = mainMenu
    }

    @objc private func showAbout() {
        NSApp.activate(ignoringOtherApps: true)
        NSApp.orderFrontStandardAboutPanel(nil)
    }

    @objc private func reloadPage() {
        if webView?.url == nil, let ready = server?.ready {
            webView?.load(URLRequest(url: ready.baseURL))
        } else {
            webView?.reload()
        }
    }

    @objc private func openInBrowser() {
        guard let url = server?.ready?.baseURL else { return }
        NSWorkspace.shared.open(url)
    }

    // MARK: - Navigation policy

    private func isLoopbackSameOrigin(_ url: URL) -> Bool {
        guard let base = server?.ready?.baseURL else { return false }
        guard url.scheme == "http" else { return false }
        return url.host == base.host && url.port == base.port
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.cancel)
            return
        }
        if isLoopbackSameOrigin(url) {
            decisionHandler(.allow)
            return
        }
        if url.scheme == "about" || url.scheme == "data" {
            decisionHandler(.allow)
            return
        }
        // Everything else stays out of the app frame; explicit user links are
        // handed to the system browser instead of navigating the shell.
        if navigationAction.navigationType == .linkActivated,
           let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https" {
            NSWorkspace.shared.open(url)
        }
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if smokeWebviewCompletion != nil {
            evaluateSmokeWebview()
        }
    }

    func webView(
        _ webView: WKWebView,
        didFailProvisionalNavigation navigation: WKNavigation!,
        withError error: Error
    ) {
        handleWebviewFailure("页面加载失败：\(error.localizedDescription)")
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        handleWebviewFailure("页面加载失败：\(error.localizedDescription)")
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        if smokeWebviewCompletion != nil {
            finishSmokeWebview(loaded: false, title: nil, jsOK: false)
            return
        }
        if !options.smokeMode {
            webView.reload()
        }
    }

    private func handleWebviewFailure(_ message: String) {
        if smokeWebviewCompletion != nil {
            smokeWebviewError = message
            finishSmokeWebview(loaded: false, title: nil, jsOK: false)
            return
        }
        guard !options.smokeMode else { return }
        let choice = showAlert(title: "工作台页面加载失败", message: message, buttons: ["重新载入", "退出"])
        if choice == 0 {
            reloadPage()
        } else {
            NSApp.terminate(nil)
        }
    }

    // MARK: - Smoke hooks

    func registerSmokeTempDir(_ url: URL) {
        smokeTempDir = url
    }

    /// Headless smoke: no window at all.  Windowed smoke: create the window and
    /// web view off-screen so the real navigation and JavaScript path runs
    /// without flashing a window on the user's desktop.
    func smokeLoadWebview(url: URL, completion: @escaping (Bool, String?, Bool) -> Void) {
        smokeWebviewCompletion = completion
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        let web = WKWebView(frame: NSRect(x: 0, y: 0, width: 1180, height: 800), configuration: configuration)
        web.navigationDelegate = self
        web.uiDelegate = self
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1180, height: 800),
            styleMask: [.titled, .closable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.contentView = web
        window.setFrameOrigin(NSPoint(x: -20000, y: -20000))
        window.isReleasedWhenClosed = false
        self.window = window
        self.webView = web
        web.load(URLRequest(url: url))
        DispatchQueue.main.asyncAfter(deadline: .now() + 25) { [weak self] in
            guard let self, self.smokeWebviewCompletion != nil else { return }
            self.smokeWebviewError = "WKWebView did not finish loading within 25 s"
            self.finishSmokeWebview(loaded: false, title: nil, jsOK: false)
        }
    }

    private func evaluateSmokeWebview() {
        guard let webView else {
            finishSmokeWebview(loaded: true, title: nil, jsOK: false)
            return
        }
        let script = """
        const meta = document.querySelector('meta[name="a5-session"]');
        const token = meta ? meta.content : '';
        const response = await fetch('/api/capabilities', {
          cache: 'no-store',
          headers: { 'x-a5-session': token }
        });
        const data = await response.json();
        const confirmed = window.confirm('a5 smoke confirm');
        return JSON.stringify({
          status: response.status,
          contract_version: data.contract_version,
          platform: data.platform,
          flash: data.capabilities ? data.capabilities.flash : null,
          confirmed: confirmed,
          title: document.title
        });
        """
        webView.callAsyncJavaScript(script, arguments: [:], in: nil, in: .page) { [weak self] result in
            DispatchQueue.main.async {
                guard let self else { return }
                switch result {
                case .success(let value):
                    guard let raw = value as? String,
                          let data = raw.data(using: .utf8),
                          let payload = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
                        self.smokeWebviewError = "WKWebView JavaScript result was not JSON"
                        self.finishSmokeWebview(loaded: true, title: nil, jsOK: false)
                        return
                    }
                    let status = (payload["status"] as? NSNumber)?.intValue ?? 0
                    let version = (payload["contract_version"] as? NSNumber)?.intValue ?? 0
                    let platform = payload["platform"] as? String ?? ""
                    let flash = (payload["flash"] as? NSNumber)?.boolValue ?? false
                    let confirmed = (payload["confirmed"] as? NSNumber)?.boolValue ?? false
                    let title = payload["title"] as? String
                    let ok = status == 200 && version == 1 && platform == "macos" && flash && confirmed
                    self.finishSmokeWebview(loaded: true, title: title, jsOK: ok)
                case .failure(let error):
                    self.smokeWebviewError = "WKWebView JavaScript failed: \(error.localizedDescription)"
                    self.finishSmokeWebview(loaded: true, title: nil, jsOK: false)
                }
            }
        }
    }

    private func finishSmokeWebview(loaded: Bool, title: String?, jsOK: Bool) {
        guard let completion = smokeWebviewCompletion else { return }
        smokeWebviewCompletion = nil
        completion(loaded, title, jsOK)
    }

    var smokeWebviewFailure: String? { smokeWebviewError }

    /// Leave the app through the real quit path so smoke tests exercise
    /// applicationShouldTerminate / applicationWillTerminate.
    func requestSmokeTermination() {
        NSApp.terminate(nil)
    }

    // MARK: - Alerts

    // WKWebView does not present JavaScript alert/confirm panels unless its
    // WKUIDelegate implements them.  Without this delegate window.confirm()
    // silently resolves to false, so every confirmed Workbench action (most
    // visibly the 9008 unlock button) would appear to do nothing in the app.
    func webView(_ webView: WKWebView,
                 runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping () -> Void) {
        _ = showAlert(title: "Action 5 Workbench", message: message, buttons: ["好"])
        completionHandler()
    }

    func webView(_ webView: WKWebView,
                 runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (Bool) -> Void) {
        if options.smokeMode { completionHandler(true); return }
        completionHandler(confirmAlert(message))
    }

    /// Returns the index of the pressed button (0 = first).
    @discardableResult
    private func showAlert(title: String, message: String, buttons: [String]) -> Int {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = message
        alert.alertStyle = .warning
        for button in buttons {
            alert.addButton(withTitle: button)
        }
        let response = alert.runModal()
        let index = Int(response.rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue)
        return max(0, min(index, buttons.count - 1))
    }

    /// A JS confirm must only be true for the explicit Continue button.  Do not
    /// reuse showAlert's index clamp here: an aborted modal has a negative raw
    /// value and would otherwise be treated as the first button (true).
    private func confirmAlert(_ message: String) -> Bool {
        let alert = NSAlert()
        alert.messageText = "Action 5 Workbench"
        alert.informativeText = message
        alert.alertStyle = .warning
        alert.addButton(withTitle: "继续")
        let cancel = alert.addButton(withTitle: "取消")
        cancel.keyEquivalent = "\u{1b}"
        return alert.runModal() == .alertFirstButtonReturn
    }

    // MARK: - Termination

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        // During startup the only window may be the ADB preflight NSAlert.  A
        // closed modal must not quit the app before the backend/main window
        // exists; only a closed main window ends the app.
        window != nil
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if shutdownFinished {
            return .terminateNow
        }
        if shuttingDown {
            return .terminateNow
        }
        shuttingDown = true
        // Synchronous stop keeps the quit path deterministic: AppKit waits for
        // this method, and the stop sequence itself is bounded (2 s shutdown +
        // 2 s SIGTERM + 1 s SIGKILL), so the app still quits promptly.
        let clean = server?.stopAndWait(reason: "application-terminate") ?? true
        shutdownClean = clean
        if let dir = smokeTempDir {
            try? FileManager.default.removeItem(at: dir)
            smokeTempDir = nil
        }
        shutdownFinished = true
        return .terminateNow
    }

    func applicationWillTerminate(_ notification: Notification) {
        // Safety net for termination paths that do not go through
        // applicationShouldTerminate.
        if !shutdownFinished {
            let clean = server?.stopAndWait(reason: "application-will-terminate") ?? true
            shutdownClean = clean
            shutdownFinished = true
        }
        if options.smokeMode {
            emitSmokeShutdownLine()
        }
    }

    private func emitSmokeShutdownLine() {
        guard !shutdownLineEmitted else { return }
        shutdownLineEmitted = true
        var payload: [String: Any] = [
            "stopped": shutdownClean,
            "server_running": server?.isRunning ?? false,
        ]
        if let failure = smokeWebviewFailure {
            payload["webview_error"] = failure
        }
        if let data = try? JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys]),
           let json = String(data: data, encoding: .utf8) {
            Console.emit("A5_SMOKE_SHUTDOWN " + json)
        }
    }
}
