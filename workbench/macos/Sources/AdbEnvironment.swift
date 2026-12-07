import Foundation

/// Host ADB environment preflight for the macOS shell.
///
/// A stale or third-party adb server on port 5037 can make the Workbench
/// camera connection fail with "ADB native USB backend is required": the
/// server speaks the libusb backend while the camera lifecycle requires the
/// bundled adb's NATIVE backend.  Inspect before starting the backend and let
/// the user terminate the conflicting server in one click.
enum AdbEnvironment {
    struct Diagnosis {
        let bundledAdbPath: String
        let serverExecutable: String?
        let usbBackend: String?
        let portOwners: [(pid: String, command: String)]
        let adbProcesses: [String]

        var serverRunning: Bool { serverExecutable != nil || !portOwners.isEmpty }

        var needsFix: Bool {
            guard serverRunning else { return false }
            if let serverExecutable, serverExecutable != bundledAdbPath { return true }
            if let usbBackend, usbBackend != "NATIVE" { return true }
            return false
        }

        var summary: String {
            var lines: [String] = []
            if let serverExecutable {
                lines.append("ADB server: \(serverExecutable)")
            } else {
                lines.append("ADB server: 未识别到服务端路径")
            }
            if let usbBackend {
                lines.append("USB backend: \(usbBackend)（工作台需要 NATIVE）")
            }
            lines.append("内置 adb: \(bundledAdbPath)")
            if !portOwners.isEmpty {
                lines.append("占用 5037 端口:")
                for owner in portOwners {
                    lines.append("  PID \(owner.pid)  \(owner.command)")
                }
            }
            if !adbProcesses.isEmpty {
                lines.append("相关 adb 进程:")
                for process in adbProcesses.prefix(6) {
                    lines.append("  \(process)")
                }
            }
            return lines.joined(separator: "\n")
        }
    }

    private static func run(_ executable: String, _ arguments: [String]) -> (Int32, String) {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: executable)
        process.arguments = arguments
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        do {
            try process.run()
        } catch {
            return (-1, "")
        }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        return (process.terminationStatus, String(decoding: data, as: UTF8.self))
    }

    static func bundledAdbURL(resourceRoot: URL) -> URL {
        resourceRoot.appendingPathComponent("runtime/platform-tools/adb")
    }

    static func inspect(resourceRoot: URL) -> Diagnosis {
        let adb = bundledAdbURL(resourceRoot: resourceRoot)
        let bundledAdbPath = adb.path
        var serverExecutable: String?
        var usbBackend: String?
        if FileManager.default.isExecutableFile(atPath: bundledAdbPath) {
            let (status, output) = run(bundledAdbPath, ["server-status"])
            if status == 0 {
                for line in output.split(separator: "\n") {
                    let text = String(line)
                    if text.hasPrefix("usb_backend: ") {
                        usbBackend = String(text.dropFirst("usb_backend: ".count)).trimmingCharacters(in: .whitespaces)
                    } else if text.hasPrefix("executable_absolute_path: ") {
                        let raw = text.dropFirst("executable_absolute_path: ".count)
                        serverExecutable = raw.trimmingCharacters(in: CharacterSet(charactersIn: " \""))
                    }
                }
            }
        }
        var portOwners: [(String, String)] = []
        let (lsofStatus, lsofOutput) = run("/usr/sbin/lsof", ["-nP", "-iTCP:5037", "-sTCP:LISTEN"])
        if lsofStatus == 0 {
            for line in lsofOutput.split(separator: "\n").dropFirst() {
                let fields = line.split(separator: " ", omittingEmptySubsequences: true)
                guard fields.count >= 2 else { continue }
                let command = String(fields[0])
                let pid = String(fields[1])
                if command == "COMMAND" { continue }
                let (_, psOutput) = run("/bin/ps", ["-p", pid, "-o", "comm="])
                let realCommand = psOutput.trimmingCharacters(in: .whitespacesAndNewlines)
                portOwners.append((pid: pid, command: realCommand.isEmpty ? command : realCommand))
            }
        }
        var adbProcesses: [String] = []
        let (pgrepStatus, pgrepOutput) = run("/usr/bin/pgrep", ["-fl", "adb"])
        if pgrepStatus == 0 {
            for line in pgrepOutput.split(separator: "\n") {
                let text = String(line)
                if text.contains(bundledAdbPath) { continue }
                // pgrep -f also matches shell commands that merely mention adb
                // (e.g. "bash -c ... adb kill-server"); keep only real adb
                // executables so the dialog is not noisy.
                let fields = text.split(separator: " ", maxSplits: 1)
                guard fields.count == 2 else { continue }
                let command = String(fields[1])
                let executable = command.split(separator: " ").first.map(String.init) ?? ""
                let base = URL(fileURLWithPath: executable).lastPathComponent
                guard base == "adb" || command.contains("platform-tools/adb") else { continue }
                adbProcesses.append(text)
            }
        }
        return Diagnosis(
            bundledAdbPath: bundledAdbPath,
            serverExecutable: serverExecutable,
            usbBackend: usbBackend,
            portOwners: portOwners,
            adbProcesses: Array(adbProcesses.prefix(12))
        )
    }

    /// Terminate conflicting adb servers and restart the bundled adb server.
    static func fix(resourceRoot: URL) -> (Bool, String) {
        let adb = bundledAdbURL(resourceRoot: resourceRoot)
        _ = run(adb.path, ["kill-server"])
        let before = inspect(resourceRoot: resourceRoot)
        for owner in before.portOwners {
            _ = run("/bin/kill", ["-TERM", owner.pid])
        }
        Thread.sleep(forTimeInterval: 1.0)
        for owner in before.portOwners {
            _ = run("/bin/kill", ["-KILL", owner.pid])
        }
        _ = run(adb.path, ["start-server"])
        let after = inspect(resourceRoot: resourceRoot)
        if after.needsFix {
            return (false, after.summary)
        }
        return (true, after.summary)
    }
}
