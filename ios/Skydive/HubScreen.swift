// The page of the hub, or the demo, in full screen.
import SwiftUI
import WebKit

struct HubScreen: View {
    let place: Place
    let leave: () -> Void
    @State private var trouble: String?
    @State private var tries = 0
    @State private var loading = true

    var body: some View {
        ZStack {
            Sky()
            HubPage(place: place, leave: leave, trouble: { trouble = $0 }, opened: { loading = false }).id(tries).ignoresSafeArea()
            if loading { ProgressView().controlSize(.large) }
            if let trouble {
                Sky()
                VStack(spacing: 18) {
                    Text(trouble).font(.headline)
                    Button { self.trouble = nil; loading = true; tries += 1 } label: { Text(say("again")).frame(maxWidth: .infinity, minHeight: 34) }.mainButton()
                    Button(action: leave) { Text(say("change")).frame(maxWidth: .infinity, minHeight: 34) }.sideButton()
                }
                .multilineTextAlignment(.center)
                .padding(22)
                .glass(30)
                .padding(24)
                .frame(maxWidth: 480)
            }
        }
    }
}

struct HubPage: UIViewRepresentable {
    static let demoStart = URL(string: "skydive-demo://app/")!
    let place: Place
    let leave: () -> Void
    let trouble: (String) -> Void
    let opened: () -> Void

    private var start: URL {
        if case .hub(let url) = place { return url }
        return Self.demoStart
    }

    func makeCoordinator() -> Guide { Guide(start: start, leave: leave, trouble: trouble, opened: opened) }

    func makeUIView(context: Context) -> WKWebView {
        let setup = WKWebViewConfiguration()
        // Dictation in a page would need the microphone. The microphone on the keyboard works without it.
        run("delete window.webkitSpeechRecognition;", in: setup)
        setup.userContentController.add(context.coordinator, name: "skydive")
        if place == .demo {
            setup.websiteDataStore = .nonPersistent()
            setup.setURLSchemeHandler(DemoFiles(), forURLScheme: "skydive-demo")
            if let file = Bundle.main.url(forResource: "demo/demo", withExtension: "js"), let code = try? String(contentsOf: file, encoding: .utf8) {
                run(code, in: setup)
            }
        }
        let page = WKWebView(frame: .zero, configuration: setup)
        page.navigationDelegate = context.coordinator
        page.uiDelegate = context.coordinator
        page.isOpaque = false
        page.backgroundColor = .clear
        page.scrollView.backgroundColor = .clear
        page.scrollView.contentInsetAdjustmentBehavior = .never     // the page itself keeps clear of the notch
        page.scrollView.bounces = false
        page.allowsLinkPreview = false
        page.load(URLRequest(url: start))
        return page
    }

    func updateUIView(_ page: WKWebView, context: Context) {}

    static func dismantleUIView(_ page: WKWebView, coordinator: Guide) {
        page.stopLoading()
        page.configuration.userContentController.removeAllScriptMessageHandlers()
    }

    private func run(_ code: String, in setup: WKWebViewConfiguration) {
        setup.userContentController.addUserScript(WKUserScript(source: code, injectionTime: .atDocumentStart, forMainFrameOnly: true))
    }
}

/// Keeps the page on the hub. Links to other places open in Safari.
@MainActor
final class Guide: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
    private let start: URL
    private let leave: () -> Void
    private let trouble: (String) -> Void
    private let opened: () -> Void

    init(start: URL, leave: @escaping () -> Void, trouble: @escaping (String) -> Void, opened: @escaping () -> Void) {
        self.start = start
        self.leave = leave
        self.trouble = trouble
        self.opened = opened
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, let from = message.frameInfo.request.url, Address.sameSite(from, start), message.body as? String == "leave" else { return }
        leave()
    }

    func webView(_ page: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        guard let url = action.request.url else { return .cancel }
        if Address.sameSite(url, start), action.targetFrame != nil { return .allow }
        if action.navigationType == .linkActivated, ["http", "https"].contains(url.scheme?.lowercased() ?? "") {
            await UIApplication.shared.open(url)
        } else if action.targetFrame?.isMainFrame == true {
            trouble(say("other"))       // the address leads somewhere else
        }
        return .cancel
    }

    func webView(_ page: WKWebView, decidePolicyFor answer: WKNavigationResponse) async -> WKNavigationResponsePolicy {
        if answer.isForMainFrame, let http = answer.response as? HTTPURLResponse, http.statusCode >= 400 {
            trouble(say(http.statusCode >= 500 ? "down" : "other"))
            return .cancel
        }
        return answer.canShowMIMEType ? .allow : .cancel
    }

    func webView(_ page: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let error = error as NSError
        // Stopped by the rules above. They have already said why.
        if (error.domain, error.code) == (NSURLErrorDomain, NSURLErrorCancelled) || (error.domain, error.code) == ("WebKitErrorDomain", 102) { return }
        trouble(say("down"))
    }

    func webView(_ page: WKWebView, didFinish navigation: WKNavigation!) {
        opened()
    }

    /// iOS may end the page in the background to save memory.
    func webViewWebContentProcessDidTerminate(_ page: WKWebView) {
        page.load(URLRequest(url: start))
    }
}

/// Hands the page and the pictures of the demo out of the app itself.
final class DemoFiles: NSObject, WKURLSchemeHandler {
    private static let types = ["html": "text/html", "js": "text/javascript", "css": "text/css", "json": "application/json",
                                "svg": "image/svg+xml", "png": "image/png", "jpg": "image/jpeg"]

    /// "/demo/..." are the pictures, everything else is the page.
    static func file(for path: String) -> URL? {
        guard let root = Bundle.main.resourceURL, !path.contains("..") else { return nil }
        if path == "/" || path.isEmpty { return root.appendingPathComponent("gui/index.html") }
        return root.appendingPathComponent(path.hasPrefix("/demo/") ? String(path.dropFirst()) : "gui" + path)
    }

    func webView(_ page: WKWebView, start task: WKURLSchemeTask) {
        guard let url = task.request.url, let file = Self.file(for: url.path), let type = Self.types[file.pathExtension], let data = try? Data(contentsOf: file),
              let answer = HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1",
                                           headerFields: ["Content-Type": "\(type); charset=utf-8", "Content-Length": String(data.count), "Cache-Control": "no-store"])
        else { return task.didFailWithError(URLError(.fileDoesNotExist)) }
        task.didReceive(answer)
        task.didReceive(data)
        task.didFinish()
    }

    func webView(_ page: WKWebView, stop task: WKURLSchemeTask) {}
}
