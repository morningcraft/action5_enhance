// Action 5 Workbench — native macOS application shell.
//
// AppKit + WKWebView shell that owns the bundled Node/Python backend.  The
// shared web frontend is served by workbench/local-server.mjs on loopback and
// loaded into a single WKWebView; quitting the app shuts the server down
// through POST /api/shutdown and, if needed, SIGTERM/SIGKILL.
import AppKit
import Darwin

/// Line-oriented stdout/stderr helpers.  Smoke markers must be flushed
/// immediately even though the app is not a console program.
enum Console {
    static func emit(_ line: String) {
        if let data = (line + "\n").data(using: .utf8) {
            FileHandle.standardOutput.write(data)
        }
        fflush(stdout)
    }

    static func emitError(_ line: String) {
        if let data = (line + "\n").data(using: .utf8) {
            FileHandle.standardError.write(data)
        }
        fflush(stderr)
    }
}

// Command line switches understood by the shell:
//   --headless        run without creating a visible window (tests / diagnostics)
//   --smoke-fixture   offline self-test: create a fixture camera, start the
//                     server against it, query /api/capabilities, print JSON
//                     and quit through the normal application termination path
let options = LaunchOptions(arguments: CommandLine.arguments)

let application = NSApplication.shared
let delegate = AppDelegate(options: options)
application.delegate = delegate
application.setActivationPolicy(options.smokeMode ? .accessory : .regular)
application.run()
