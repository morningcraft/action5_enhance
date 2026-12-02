import Darwin
import Foundation

/// Owns the bundled Node backend process and its lifecycle.
///
/// Start sequence: spawn `runtime/node/bin/node workbench/local-server.mjs ...`,
/// read stdout until the `http://127.0.0.1:<port>/` line appears, then read the
/// one-time session token from the served index page.
///
/// Stop sequence: POST /api/shutdown (2 s) -> SIGTERM (2 s) -> SIGKILL (1 s),
/// then best-effort cleanup of any child process the server spawned.
final class WorkbenchServer {
    struct Ready {
        let baseURL: URL
        let sessionToken: String?
    }

    enum StartError: Error, CustomStringConvertible {
        case failure(String)

        var description: String {
            switch self {
            case .failure(let message): return message
            }
        }
    }

    private let resourceRoot: URL
    private let appSupport: URL
    private let version: String
    private let label: String
    private let logURL: URL

    private var process: Process?
    private var stdoutPipe: Pipe?
    private var stderrPipe: Pipe?
    private var stdoutRemainder = ""
    private var stderrTail: [String] = []
    private let stateLock = NSLock()
    private var logHandle: FileHandle?
    private var startCompletion: ((Result<Ready, StartError>) -> Void)?
    private var startTimer: DispatchWorkItem?
    private(set) var ready: Ready?
    private(set) var stopping = false
    private(set) var stopped = false

    /// Called on the main queue if the server exits after it was reported ready
    /// but before the app asked it to stop (crash, port conflict, ...).
    var onUnexpectedExit: ((String) -> Void)?

    init(resourceRoot: URL, appSupport: URL, version: String, label: String) {
        self.resourceRoot = resourceRoot
        self.appSupport = appSupport
        self.version = version
        self.label = label
        self.logURL = appSupport.appendingPathComponent("Logs/server.log")
    }

    var nodeURL: URL { resourceRoot.appendingPathComponent("runtime/node/bin/node") }
    var pythonURL: URL { resourceRoot.appendingPathComponent("runtime/python/bin/python3") }
    var platformToolsURL: URL { resourceRoot.appendingPathComponent("runtime/platform-tools") }

    var stderrSummary: String {
        stateLock.lock()
        defer { stateLock.unlock() }
        return stderrTail.suffix(20).joined(separator: "\n")
    }

    var isRunning: Bool {
        process?.isRunning == true
    }

    private var serverScript: URL {
        resourceRoot.appendingPathComponent("workbench/local-server.mjs")
    }

    private var bundledBundles: URL {
        resourceRoot.appendingPathComponent("dist/workbench-acceptance")
    }

    private var webDist: URL {
        resourceRoot.appendingPathComponent("dist/web-dist")
    }

    // MARK: - Start

    func start(
        fixture: String?,
        camera: String?,
        completion: @escaping (Result<Ready, StartError>) -> Void
    ) {
        guard process == nil else {
            completion(.failure(.failure("本地服务已在运行。")))
            return
        }
        guard FileManager.default.isExecutableFile(atPath: nodeURL.path) else {
            completion(.failure(.failure("内置 Node 运行时缺失：\(nodeURL.path)")))
            return
        }
        guard FileManager.default.isExecutableFile(atPath: pythonURL.path) else {
            completion(.failure(.failure("内置 Python 运行时缺失：\(pythonURL.path)")))
            return
        }
        guard FileManager.default.fileExists(atPath: serverScript.path) else {
            completion(.failure(.failure("工作台服务脚本缺失：\(serverScript.path)")))
            return
        }
        do {
            try prepareDirectories()
        } catch {
            completion(.failure(.failure("无法创建应用数据目录：\(error.localizedDescription)")))
            return
        }

        stateLock.lock()
        stderrTail.removeAll()
        stdoutRemainder = ""
        stateLock.unlock()
        startCompletion = completion
        ready = nil
        stopped = false
        stopping = false

        let arguments = launchArguments(fixture: fixture, camera: camera)
        var environment = ProcessInfo.processInfo.environment
        let pythonBin = pythonURL.deletingLastPathComponent().path
        let fallbackPath = environment["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin"
        environment["PATH"] = "\(platformToolsURL.path):\(pythonBin):\(fallbackPath)"
        environment["A5_PYTHON"] = pythonURL.path
        environment["A5_PREP_PYTHON"] = pythonURL.path
        environment["A5_PREP_STATE_DIR"] = appSupport.appendingPathComponent("Prep").path
        environment["A5_IMAGES_DIR"] = appSupport.appendingPathComponent("Images").path
        environment["PYTHONUNBUFFERED"] = "1"
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        // pyusb/edlclient look for libusb through dyld's fallback path; keep the
        // bundled copy visible while the server and its Python children run.
        let runtimeLib = resourceRoot.appendingPathComponent("runtime/lib").path
        if let existing = environment["DYLD_FALLBACK_LIBRARY_PATH"], !existing.isEmpty {
            environment["DYLD_FALLBACK_LIBRARY_PATH"] = "\(runtimeLib):\(existing)"
        } else {
            environment["DYLD_FALLBACK_LIBRARY_PATH"] = runtimeLib
        }

        appendLog("""

        ==== \(Self.timestamp()) starting server ====
        command: \(([nodeURL.path] + arguments).joined(separator: " "))
        imports: \(appSupport.appendingPathComponent("Packages").path)
        """)

        let stdout = Pipe()
        let stderr = Pipe()
        let child = Process()
        child.executableURL = nodeURL
        child.arguments = arguments
        child.currentDirectoryURL = resourceRoot
        child.environment = environment
        child.standardOutput = stdout
        child.standardError = stderr
        child.standardInput = FileHandle.nullDevice

        stdout.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty {
                handle.readabilityHandler = nil
                return
            }
            self?.consumeStdout(data)
        }
        stderr.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty {
                handle.readabilityHandler = nil
                return
            }
            self?.consumeStderr(data)
        }
        child.terminationHandler = { [weak self] terminated in
            DispatchQueue.main.async {
                self?.handleTermination(terminated)
            }
        }

        do {
            try child.run()
        } catch {
            appendLog("spawn failed: \(error.localizedDescription)")
            startCompletion = nil
            completion(.failure(.failure("无法启动本地服务：\(error.localizedDescription)")))
            return
        }
        process = child
        stdoutPipe = stdout
        stderrPipe = stderr

        let timer = DispatchWorkItem { [weak self] in
            guard let self, self.startCompletion != nil else { return }
            let summary = self.stderrSummary
            self.failStart("本地服务在 45 秒内没有报告地址。\n" + summary)
        }
        startTimer = timer
        DispatchQueue.main.asyncAfter(deadline: .now() + 45, execute: timer)
    }

    private func launchArguments(fixture: String?, camera: String?) -> [String] {
        let trustKeys = [
            resourceRoot.appendingPathComponent("workbench/release-public.pem").path,
            resourceRoot.appendingPathComponent("workbench/capability-release-public.pem").path,
        ].flatMap { ["--trust-key", $0] }
        let releaseArgs = FileManager.default.fileExists(
            atPath: bundledBundles.appendingPathComponent("build.json.sig").path
        ) ? ["--release-key", resourceRoot.appendingPathComponent("workbench/release-public.pem").path] : []
        if let fixture {
            return [
                serverScript.path,
                "--fixture", fixture,
                "--bundles", bundledBundles.path,
                "--imports", appSupport.appendingPathComponent("Packages").path,
                "--prep-state", appSupport.appendingPathComponent("Prep").path,
                "--images", appSupport.appendingPathComponent("Images").path,
                "--prep-python", pythonURL.path,
                "--web-dist", webDist.path,
                "--platform", "macos",
                "--label", label,
            ] + trustKeys + releaseArgs
        }
        let serial = (camera ?? "").uppercased()
        return [
            serverScript.path,
            "--camera", serial,
            "--bundles", bundledBundles.path,
            "--imports", appSupport.appendingPathComponent("Packages").path,
            "--prep-state", appSupport.appendingPathComponent("Prep").path,
            "--images", appSupport.appendingPathComponent("Images").path,
            "--prep-python", pythonURL.path,
            "--web-dist", webDist.path,
            "--platform", "macos",
            "--label", label,
        ] + trustKeys + releaseArgs
    }

    private func prepareDirectories() throws {
        let fileManager = FileManager.default
        for directory in ["Packages", "Prep", "Images", "Logs"] {
            try fileManager.createDirectory(
                at: appSupport.appendingPathComponent(directory),
                withIntermediateDirectories: true
            )
        }
        if !fileManager.fileExists(atPath: logURL.path) {
            fileManager.createFile(atPath: logURL.path, contents: nil)
        }
        if logHandle == nil {
            logHandle = try FileHandle(forWritingTo: logURL)
            try logHandle?.seekToEnd()
        }
    }

    // MARK: - Stream parsing

    private func consumeStdout(_ data: Data) {
        guard let text = String(data: data, encoding: .utf8) else { return }
        appendLog("[stdout] " + text.trimmingCharacters(in: .newlines))
        var lines: [String] = []
        stateLock.lock()
        stdoutRemainder += text
        while let newline = stdoutRemainder.firstIndex(of: "\n") {
            lines.append(String(stdoutRemainder[..<newline]))
            stdoutRemainder = String(stdoutRemainder[stdoutRemainder.index(after: newline)...])
        }
        stateLock.unlock()
        for line in lines {
            if let url = Self.loopbackURL(from: line), ready == nil {
                DispatchQueue.main.async { [weak self] in
                    self?.handleReady(url)
                }
            }
        }
    }

    private func consumeStderr(_ data: Data) {
        guard let text = String(data: data, encoding: .utf8) else { return }
        stateLock.lock()
        stderrTail.append(contentsOf: text.split(separator: "\n", omittingEmptySubsequences: false).map(String.init))
        if stderrTail.count > 200 {
            stderrTail.removeFirst(stderrTail.count - 200)
        }
        stateLock.unlock()
        appendLog("[stderr] " + text.trimmingCharacters(in: .newlines))
    }

    static func loopbackURL(from line: String) -> URL? {
        let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)
        guard trimmed.hasPrefix("http://127.0.0.1:"), trimmed.hasSuffix("/") else { return nil }
        let hostPart = trimmed.dropFirst("http://127.0.0.1:".count).dropLast()
        guard !hostPart.isEmpty, hostPart.allSatisfy({ $0.isNumber }),
              let port = Int(hostPart), port > 0, port <= 65535 else { return nil }
        return URL(string: trimmed)
    }

    private func handleReady(_ url: URL) {
        guard startCompletion != nil else { return }
        var token: String?
        let page = HTTP.get(url, timeout: 3.0)
        if page.status == 200 {
            token = Self.sessionToken(in: page.text)
        }
        let ready = Ready(baseURL: url, sessionToken: token)
        self.ready = ready
        startTimer?.cancel()
        startTimer = nil
        let completion = startCompletion
        startCompletion = nil
        appendLog("server ready at \(url.absoluteString) (session token: \(token == nil ? "missing" : "ok"))")
        completion?(.success(ready))
    }

    static func sessionToken(in html: String) -> String? {
        guard let expression = try? NSRegularExpression(
            pattern: "name=\"a5-session\" content=\"([^\"]+)\""
        ) else { return nil }
        let range = NSRange(location: 0, length: (html as NSString).length)
        guard let match = expression.firstMatch(in: html, range: range),
              match.numberOfRanges > 1 else { return nil }
        let token = (html as NSString).substring(with: match.range(at: 1))
        return token.isEmpty ? nil : token
    }

    private func failStart(_ message: String) {
        startTimer?.cancel()
        startTimer = nil
        let completion = startCompletion
        startCompletion = nil
        appendLog("start failure: \(message)")
        if let process, process.isRunning {
            _ = stopAndWait(reason: "start-failure")
        }
        completion?(.failure(.failure(message)))
    }

    private func handleTermination(_ terminated: Process) {
        let wasStarting = startCompletion != nil
        if wasStarting {
            failStart("本地服务提前退出（代码 \(terminated.terminationStatus)）。\n" + stderrSummary)
            return
        }
        if !stopping && !stopped {
            appendLog("server exited unexpectedly (status \(terminated.terminationStatus))")
            onUnexpectedExit?(stderrSummary)
        }
    }

    // MARK: - Stop

    /// Stop the server and wait until the process is gone.  Safe to call more
    /// than once; later calls return the first result.
    @discardableResult
    func stopAndWait(reason: String = "quit") -> Bool {
        if stopped { return true }
        stopping = true
        guard let child = process else {
            stopped = true
            return true
        }
        appendLog("==== \(Self.timestamp()) stopping server (\(reason)) pid=\(child.processIdentifier) ====")
        var shutdownStatus: Int?
        if let ready, child.isRunning {
            let endpoint = ready.baseURL.appendingPathComponent("api/shutdown")
            let response = HTTP.post(
                endpoint,
                headers: ["x-a5-session": ready.sessionToken ?? ""],
                timeout: 2.0
            )
            shutdownStatus = response.status == 200 ? 200 : response.status
            appendLog("POST /api/shutdown status=\(response.status) error=\(response.error ?? "-")")
        }
        if child.isRunning {
            waitUntilExit(child, timeout: 2.0)
        }
        if child.isRunning {
            appendLog("sending SIGTERM to pid \(child.processIdentifier)")
            child.terminate()
            waitUntilExit(child, timeout: 2.0)
        }
        if child.isRunning {
            appendLog("sending SIGKILL to pid \(child.processIdentifier)")
            kill(child.processIdentifier, SIGKILL)
            waitUntilExit(child, timeout: 1.0)
        }
        let clean = !child.isRunning
        if !clean {
            appendLog("server process still running after SIGKILL")
            terminateChildProcesses(of: child.processIdentifier)
        }
        closePipes()
        process = nil
        stopped = true
        stopping = false
        appendLog("server stopped cleanly=\(clean) shutdown=\(shutdownStatus.map(String.init) ?? "n/a")")
        return clean
    }

    private func waitUntilExit(_ child: Process, timeout: TimeInterval) {
        let deadline = Date().addingTimeInterval(timeout)
        while child.isRunning && Date() < deadline {
            Thread.sleep(forTimeInterval: 0.05)
        }
    }

    private func terminateChildProcesses(of parent: Int32) {
        let pkill = Process()
        pkill.executableURL = URL(fileURLWithPath: "/usr/bin/pkill")
        pkill.arguments = ["-TERM", "-P", String(parent)]
        pkill.standardOutput = Pipe()
        pkill.standardError = Pipe()
        try? pkill.run()
        pkill.waitUntilExit()
    }

    private func closePipes() {
        stdoutPipe?.fileHandleForReading.readabilityHandler = nil
        stderrPipe?.fileHandleForReading.readabilityHandler = nil
        stdoutPipe = nil
        stderrPipe = nil
    }

    // MARK: - Queries

    func fetchCapabilities() -> [String: Any]? {
        guard let ready else { return nil }
        let response = HTTP.get(
            ready.baseURL.appendingPathComponent("api/capabilities"),
            headers: ["x-a5-session": ready.sessionToken ?? ""],
            timeout: 5.0
        )
        guard response.status == 200 else { return nil }
        return response.json
    }

    func fetchState() -> (ok: Bool, code: Int) {
        guard let ready else { return (false, 0) }
        let response = HTTP.get(
            ready.baseURL.appendingPathComponent("api/state"),
            headers: ["x-a5-session": ready.sessionToken ?? ""],
            timeout: 30.0
        )
        return (response.status == 200 && response.json != nil, response.status)
    }

    // MARK: - Logging

    private func appendLog(_ message: String) {
        stateLock.lock()
        defer { stateLock.unlock() }
        guard let logHandle else { return }
        let line = message.hasSuffix("\n") ? message : message + "\n"
        if let data = line.data(using: .utf8) {
            try? logHandle.write(contentsOf: data)
        }
    }

    private static func timestamp() -> String {
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyy-MM-dd HH:mm:ss"
        return formatter.string(from: Date())
    }
}
