import Foundation

/// Minimal synchronous HTTP helpers for loopback calls (capabilities, session
/// token, /api/shutdown).  The App is not a networking client otherwise; the
/// WKWebView owns the real UI traffic.
enum HTTP {
    struct Response {
        let status: Int
        let data: Data
        let error: String?

        var text: String { String(data: data, encoding: .utf8) ?? "" }

        var json: [String: Any]? {
            (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        }
    }

    static func get(
        _ url: URL,
        headers: [String: String] = [:],
        timeout: TimeInterval = 2.5
    ) -> Response {
        request(url, method: "GET", headers: headers, body: nil, timeout: timeout)
    }

    static func post(
        _ url: URL,
        headers: [String: String] = [:],
        body: Data? = nil,
        timeout: TimeInterval = 2.5
    ) -> Response {
        request(url, method: "POST", headers: headers, body: body, timeout: timeout)
    }

    static func request(
        _ url: URL,
        method: String,
        headers: [String: String],
        body: Data?,
        timeout: TimeInterval
    ) -> Response {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = timeout
        configuration.timeoutIntervalForResource = timeout
        configuration.requestCachePolicy = .reloadIgnoringLocalCacheData
        configuration.httpShouldSetCookies = false
        configuration.httpCookieAcceptPolicy = .never
        let session = URLSession(configuration: configuration)
        defer { session.finishTasksAndInvalidate() }

        var request = URLRequest(
            url: url,
            cachePolicy: .reloadIgnoringLocalCacheData,
            timeoutInterval: timeout
        )
        request.httpMethod = method
        for (name, value) in headers {
            request.setValue(value, forHTTPHeaderField: name)
        }
        if let body {
            request.httpBody = body
        }

        let semaphore = DispatchSemaphore(value: 0)
        var result = Response(status: 0, data: Data(), error: "timeout")
        let task = session.dataTask(with: request) { data, response, error in
            if let error {
                result = Response(status: 0, data: Data(), error: error.localizedDescription)
            } else {
                let status = (response as? HTTPURLResponse)?.statusCode ?? 0
                result = Response(status: status, data: data ?? Data(), error: nil)
            }
            semaphore.signal()
        }
        task.resume()
        if semaphore.wait(timeout: .now() + timeout + 0.5) == .timedOut {
            task.cancel()
            return Response(status: 0, data: Data(), error: "timeout")
        }
        return result
    }
}
