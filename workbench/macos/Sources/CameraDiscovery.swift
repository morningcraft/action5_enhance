import Foundation

/// Finds the Action 5 Pro serial from the macOS USB inventory.
///
/// The product string macOS receives is `OsmoAction5pro_SN:XXXXXXXX`; both
/// `ioreg -p IOUSB -l -w 0` and `system_profiler SPUSBDataType -json` expose it.
/// The eight hex characters are the same identifier the browser version asks
/// the user to type.
enum CameraDiscovery {
    static let pattern = "OsmoAction5pro_SN:([0-9A-Fa-f]{8})"
    private static let ioreg = "/usr/sbin/ioreg"
    private static let systemProfiler = "/usr/sbin/system_profiler"

    /// Returns unique uppercase serials.  An explicit override (A5_CAMERA or
    /// --camera) wins over USB discovery.
    static func serials(override: String?) -> [String] {
        if let override = override?.trimmingCharacters(in: .whitespacesAndNewlines),
           isValid(override) {
            return [override.uppercased()]
        }
        var found = Set<String>()
        let sources = [
            run(ioreg, ["-p", "IOUSB", "-l", "-w", "0"]),
            run(systemProfiler, ["SPUSBDataType", "-json"]),
        ]
        for source in sources {
            guard let source else { continue }
            for serial in matches(in: source) {
                found.insert(serial.uppercased())
            }
        }
        return found.sorted()
    }

    static func isValid(_ value: String) -> Bool {
        value.range(of: "^[0-9A-Fa-f]{8}$", options: .regularExpression) != nil
    }

    private static func matches(in text: String) -> [String] {
        guard let expression = try? NSRegularExpression(pattern: pattern) else { return [] }
        let range = NSRange(location: 0, length: (text as NSString).length)
        return expression.matches(in: text, range: range).compactMap { match in
            guard match.numberOfRanges > 1 else { return nil }
            return (text as NSString).substring(with: match.range(at: 1))
        }
    }

    private static func run(_ path: String, _ arguments: [String]) -> String? {
        guard FileManager.default.isExecutableFile(atPath: path) else { return nil }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: path)
        process.arguments = arguments
        let stdout = Pipe()
        process.standardOutput = stdout
        process.standardError = Pipe()
        do {
            try process.run()
        } catch {
            return nil
        }
        let data = stdout.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        return String(data: data, encoding: .utf8)
    }
}
