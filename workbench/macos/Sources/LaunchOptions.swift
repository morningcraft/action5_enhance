import Foundation

/// Parsed command line switches for the App shell.
struct LaunchOptions {
    let smokeFixture: Bool
    let headless: Bool
    let cameraOverride: String?

    /// Offline self-test mode (no camera discovery, fixture camera only).
    var smokeMode: Bool { smokeFixture }

    init(arguments: [String]) {
        var smoke = false
        var headless = false
        var camera: String?
        var iterator = arguments.dropFirst().makeIterator()
        while let argument = iterator.next() {
            switch argument {
            case "--smoke-fixture":
                smoke = true
            case "--headless":
                headless = true
            case "--camera":
                camera = iterator.next()
            default:
                break
            }
        }
        if let environment = ProcessInfo.processInfo.environment["A5_CAMERA"],
           !environment.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            camera = environment
        }
        self.smokeFixture = smoke
        self.headless = headless
        self.cameraOverride = camera
    }
}
