// Skydive for iPhone: a start screen for the address of the hub, and the hub's own page in full screen.
import SwiftUI

enum Place: Equatable {
    case demo
    case hub(URL)
}

@main
struct SkydiveApp: App {
    @State private var place = SkydiveApp.saved()

    var body: some Scene {
        WindowGroup {
            if let place {
                HubScreen(place: place, leave: leave)
            } else {
                StartScreen(open: open)
            }
        }
    }

    /// The simulator check starts the app with "-hub demo" or "-hub http://...".
    private static func saved() -> Place? {
        guard let text = UserDefaults.standard.string(forKey: "hub") else { return nil }
        if text == "demo" { return .demo }
        guard case .good(let url) = Address.clean(text) else { return nil }
        return .hub(url)
    }

    private func open(_ next: Place) {
        if case .hub(let url) = next {
            UserDefaults.standard.set(url.absoluteString, forKey: "hub")
            UserDefaults.standard.set(url.absoluteString, forKey: "last")
        }
        place = next
    }

    private func leave() {
        UserDefaults.standard.removeObject(forKey: "hub")
        place = nil
    }
}
