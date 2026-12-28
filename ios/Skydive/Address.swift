// What counts as the address of a hub, and whether a hub answers there.
import Foundation

enum Address {
    enum Result: Equatable {
        case good(URL)
        case bad        // not a web address
        case plain      // http outside the own network: the password would be readable on the way
    }

    enum Answer {
        case hub, other, down
    }

    private static let home = #"localhost|127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|[a-z0-9-]+\.local"#

    static func isHome(_ host: String) -> Bool {
        host.lowercased().range(of: "^(\(home))$", options: .regularExpression) != nil
    }

    /// Keeps only scheme, host and port.
    static func clean(_ text: String) -> Result {
        var text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if !text.contains("://") {
            let host = text.prefix { $0 != "/" && $0 != ":" }
            text = (isHome(String(host)) ? "http://" : "https://") + text
        }
        guard text.range(of: #"^[A-Za-z]+://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[^\s]*)?$"#, options: .regularExpression) != nil,
              let parts = URLComponents(string: text), let scheme = parts.scheme?.lowercased(), let host = parts.host?.lowercased(),
              ["http", "https"].contains(scheme), !host.isEmpty, parts.port.map({ (1...65535).contains($0) }) ?? true
        else { return .bad }
        if scheme == "http" && !isHome(host) { return .plain }
        var short = URLComponents()
        short.scheme = scheme
        short.host = host
        short.port = parts.port
        return short.url.map(Result.good) ?? .bad
    }

    static func sameSite(_ one: URL, _ two: URL) -> Bool {
        func port(_ url: URL) -> Int { url.port ?? (url.scheme?.lowercased() == "https" ? 443 : 80) }
        return one.scheme?.lowercased() == two.scheme?.lowercased() && one.host?.lowercased() == two.host?.lowercased() && port(one) == port(two)
    }

    /// Without a login the hub answers /api/state with 401 and JSON.
    static func check(_ hub: URL) async -> Answer {
        let request = URLRequest(url: hub.appendingPathComponent("api/state"), cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 12)
        let session = URLSession(configuration: .ephemeral, delegate: StayHere(), delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        guard let (_, answer) = try? await session.data(for: request), let answer = answer as? HTTPURLResponse else { return .down }
        return [200, 401].contains(answer.statusCode) && answer.mimeType == "application/json" ? .hub : .other
    }

    /// A hub never sends the app to another address.
    private final class StayHere: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
            completionHandler(nil)
        }
    }
}
