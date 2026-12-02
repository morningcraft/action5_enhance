import Darwin
import Foundation

/// Offline self-test used by `workbench/macos/smoke-test.mjs` and by humans
/// verifying the packaged app without a camera.
///
/// It creates a temporary fixture camera with `tools/lifecycle.py init`, starts
/// the bundled server against it, loads the shared frontend in WKWebView (unless
/// `--headless`), queries `/api/capabilities` from both the app and the page,
/// prints one JSON marker line and then leaves through the normal application
/// termination path (so /api/shutdown + SIGTERM/SIGKILL are exercised too).
final class SmokeRunner {
    private weak var app: AppDelegate?
    private let options: LaunchOptions
    private let startedAt = Date()
    private var server: WorkbenchServer?
    private var tempDir: URL?
    private var fixtureDir: URL?
    private var stage = "init"

    init(app: AppDelegate, options: LaunchOptions) {
        self.app = app
        self.options = options
    }

    func run() {
        DispatchQueue.global(qos: .userInitiated).async { [self] in
            execute()
        }
    }

    // MARK: - Off-main steps

    private func execute() {
        do {
            let temp = FileManager.default.temporaryDirectory
                .appendingPathComponent("Action5Workbench-smoke-\(ProcessInfo.processInfo.processIdentifier)")
            if FileManager.default.fileExists(atPath: temp.path) {
                try FileManager.default.removeItem(at: temp)
            }
            try FileManager.default.createDirectory(at: temp, withIntermediateDirectories: true)
            tempDir = temp
            let camera = temp.appendingPathComponent("camera")
            fixtureDir = camera
            if let app {
                DispatchQueue.main.async { app.registerSmokeTempDir(temp) }
            }
            stage = "fixture"
            try initializeFixture(camera)
            stage = "server"
            DispatchQueue.main.async { [self] in
                startServer()
            }
        } catch {
            fail(stage: stage, message: "\(error)")
        }
    }

    private func initializeFixture(_ target: URL) throws {
        guard let app else { throw SmokeError("application delegate unavailable") }
        let python = app.resourceRoot.appendingPathComponent("runtime/python/bin/python3")
        let lifecycle = app.resourceRoot.appendingPathComponent("tools/lifecycle.py")
        guard FileManager.default.isExecutableFile(atPath: python.path) else {
            throw SmokeError("bundled Python missing at \(python.path)")
        }
        guard FileManager.default.fileExists(atPath: lifecycle.path) else {
            throw SmokeError("tools/lifecycle.py missing at \(lifecycle.path)")
        }
        let process = Process()
        process.executableURL = python
        process.arguments = ["-B", lifecycle.path, "--fixture", target.path, "init"]
        var environment = ProcessInfo.processInfo.environment
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        process.environment = environment
        let stdout = Pipe()
        let stderr = Pipe()
        process.standardOutput = stdout
        process.standardError = stderr
        try process.run()
        process.waitUntilExit()
        let errorText = String(
            data: stderr.fileHandleForReading.readDataToEndOfFile(),
            encoding: .utf8
        ) ?? ""
        let outputText = String(
            data: stdout.fileHandleForReading.readDataToEndOfFile(),
            encoding: .utf8
        ) ?? ""
        guard process.terminationStatus == 0 else {
            throw SmokeError(
                "fixture init failed (status \(process.terminationStatus)): "
                    + (errorText.isEmpty ? outputText : errorText)
            )
        }
    }

    // MARK: - Server steps (main thread)

    private func startServer() {
        guard let app else {
            fail(stage: "server", message: "application delegate unavailable")
            return
        }
        guard let fixtureDir else {
            fail(stage: "server", message: "fixture directory missing")
            return
        }
        let server = WorkbenchServer(
            resourceRoot: app.resourceRoot,
            appSupport: app.appSupport,
            version: app.version,
            label: app.label
        )
        self.server = server
        app.adoptServerForSmoke(server)
        server.start(fixture: fixtureDir.path, camera: nil) { [self] result in
            switch result {
            case .failure(let error):
                fail(stage: "server", message: error.description)
            case .success(let ready):
                collect(ready: ready)
            }
        }
    }

    private func collect(ready: WorkbenchServer.Ready) {
        stage = "capabilities"
        DispatchQueue.global(qos: .userInitiated).async { [self] in
            guard let server else {
                fail(stage: "capabilities", message: "server handle missing")
                return
            }
            guard let capabilities = server.fetchCapabilities() else {
                fail(stage: "capabilities", message: "GET /api/capabilities did not return JSON")
                return
            }
            stage = "state"
            let state = server.fetchState()
            verifyWebview(ready: ready) { [self] loaded, title, jsOK in
                report(
                    ready: ready,
                    capabilities: capabilities,
                    state: state,
                    webviewLoaded: loaded,
                    webviewTitle: title,
                    webviewJSCapabilities: jsOK
                )
            }
        }
    }

    private func verifyWebview(
        ready: WorkbenchServer.Ready,
        completion: @escaping (Bool, String?, Bool) -> Void
    ) {
        if options.headless {
            DispatchQueue.main.async { completion(false, nil, false) }
            return
        }
        DispatchQueue.main.async { [self] in
            guard let app else {
                completion(false, nil, false)
                return
            }
            app.smokeLoadWebview(url: ready.baseURL) { loaded, title, jsOK in
                DispatchQueue.global(qos: .userInitiated).async {
                    completion(loaded, title, jsOK)
                }
            }
        }
    }

    // MARK: - Reporting

    private func report(
        ready: WorkbenchServer.Ready,
        capabilities: [String: Any],
        state: (ok: Bool, code: Int),
        webviewLoaded: Bool,
        webviewTitle: String?,
        webviewJSCapabilities: Bool
    ) {
        stage = "report"
        guard let app else {
            fail(stage: "report", message: "application delegate unavailable")
            return
        }
        let capabilityTable = capabilities["capabilities"] as? [String: Any] ?? [:]
        var payload: [String: Any] = [
            "mode": options.headless ? "headless" : "webview",
            "contract_version": (capabilities["contract_version"] as? NSNumber)?.intValue ?? 0,
            "platform": capabilities["platform"] as? String ?? "",
            "app_version": capabilities["app_version"] as? String ?? "",
            "capabilities": capabilityTable,
            "capabilities_flash": (capabilityTable["flash"] as? NSNumber)?.boolValue ?? false,
            "capabilities_edl": (capabilityTable["edl"] as? NSNumber)?.boolValue ?? false,
            "capabilities_adb": (capabilityTable["adb"] as? NSNumber)?.boolValue ?? false,
            "capabilities_shutdown": (capabilityTable["shutdown"] as? NSNumber)?.boolValue ?? false,
            "state_ok": state.ok,
            "state_status": state.code,
            "webview_loaded": webviewLoaded,
            "webview_title": webviewTitle ?? "",
            "webview_js_capabilities": webviewJSCapabilities,
            "webview_error": app.smokeWebviewFailure ?? "",
            "fixture_init": "ok",
            "base_url": ready.baseURL.absoluteString,
            "session_token": ready.sessionToken == nil ? "missing" : "ok",
            "bundle_path": Bundle.main.bundlePath,
            "resource_root": app.resourceRoot.path,
            "node_version": runtimeVersion(
                executable: app.resourceRoot.appendingPathComponent("runtime/node/bin/node")
            ) ?? "missing",
            "python_version": runtimeVersion(
                executable: app.resourceRoot.appendingPathComponent("runtime/python/bin/python3")
            ) ?? "missing",
            "elapsed_seconds": (Date().timeIntervalSince(startedAt) * 1000).rounded() / 1000,
        ]
        if let webDist = capabilities["web_dist_sha256"] as? String {
            payload["web_dist_sha256"] = webDist
        }
        if let data = try? JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys]),
           let json = String(data: data, encoding: .utf8) {
            Console.emit("A5_SMOKE_RESULT " + json)
        } else {
            fail(stage: "report", message: "could not encode smoke JSON")
            return
        }
        DispatchQueue.main.async {
            app.requestSmokeTermination()
        }
    }

    private func runtimeVersion(executable: URL) -> String? {
        guard FileManager.default.isExecutableFile(atPath: executable.path) else { return nil }
        let process = Process()
        process.executableURL = executable
        process.arguments = ["--version"]
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = Pipe()
        do {
            try process.run()
        } catch {
            return nil
        }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        guard process.terminationStatus == 0 else { return nil }
        return String(data: data, encoding: .utf8)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func fail(stage: String, message: String) {
        var payload: [String: Any] = ["stage": stage, "message": message]
        if let server {
            payload["server_running"] = server.isRunning
        }
        if let data = try? JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys]),
           let json = String(data: data, encoding: .utf8) {
            Console.emit("A5_SMOKE_ERROR " + json)
        }
        Console.emitError("smoke fixture failed at \(stage): \(message)")
        let cleanup = { [self] in
            if let server {
                _ = server.stopAndWait(reason: "smoke-failure")
            }
            if let tempDir {
                try? FileManager.default.removeItem(at: tempDir)
            }
            DispatchQueue.main.async {
                exit(1)
            }
        }
        if Thread.isMainThread {
            DispatchQueue.global(qos: .userInitiated).async(execute: cleanup)
        } else {
            cleanup()
        }
    }
}

struct SmokeError: Error, CustomStringConvertible {
    let message: String

    init(_ message: String) {
        self.message = message
    }

    var description: String { message }
}
