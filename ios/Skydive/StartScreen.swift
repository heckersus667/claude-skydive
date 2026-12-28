// The first screen: the address of the hub, or the demo.
import SwiftUI

struct StartScreen: View {
    let open: (Place) -> Void
    @State private var address = UserDefaults.standard.string(forKey: "last") ?? ""
    @State private var problem: String?
    @State private var checking = false
    @FocusState private var typing: Bool

    var body: some View {
        ZStack {
            Sky()
            ScrollView {
                VStack(spacing: 22) {
                    Image("Logo").resizable().frame(width: 96, height: 96)
                        .clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
                        .shadow(color: .black.opacity(0.18), radius: 16, y: 8)
                        .accessibilityHidden(true)
                    VStack(spacing: 6) {
                        Text("Skydive").font(.largeTitle.bold())
                        Text(say("lead")).foregroundStyle(Color.soft)
                    }
                    card
                    VStack(spacing: 10) {
                        Button { open(.demo) } label: { Text(say("demo")).frame(maxWidth: .infinity, minHeight: 34) }
                            .sideButton()
                        Text(say("demo.note")).font(.footnote).foregroundStyle(Color.soft)
                    }
                    Text(say("limits")).font(.footnote).foregroundStyle(Color.soft)
                }
                .multilineTextAlignment(.center)
                .padding(24)
                .padding(.top, 24)
                .frame(maxWidth: 480)
                .frame(maxWidth: .infinity)
            }
            .scrollDismissesKeyboard(.interactively)
        }
    }

    private var card: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(say("address")).font(.subheadline.weight(.semibold))
            TextField("", text: $address, prompt: Text(verbatim: "https://my-hub.example").foregroundColor(.soft))
                .keyboardType(.URL).textContentType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                .submitLabel(.go).focused($typing).onSubmit(connect)
                .accessibilityLabel(say("address"))
                .padding(.horizontal, 16).frame(minHeight: 50)
                .background(Color.primary.opacity(0.07), in: Capsule())
            if let problem {
                Text(problem).font(.footnote.weight(.medium)).foregroundStyle(Color("Alarm")).fixedSize(horizontal: false, vertical: true)
            }
            Button(action: connect) {
                HStack(spacing: 8) {
                    if checking { ProgressView() }
                    Text(say(checking ? "checking" : "connect")).fontWeight(.semibold)
                }
                .frame(maxWidth: .infinity, minHeight: 34)
            }
            .mainButton()
            .allowsHitTesting(!checking)
        }
        .multilineTextAlignment(.leading)
        .padding(18)
        .glass(30)
    }

    private func connect() {
        guard !checking else { return }
        switch Address.clean(address) {
        case .bad: problem = say("bad")
        case .plain: problem = say("plain")
        case .good(let url):
            typing = false
            problem = nil
            checking = true
            Task { @MainActor in
                let answer = await Address.check(url)
                checking = false
                switch answer {
                case .hub: open(.hub(url))
                case .other: problem = say("other")
                case .down: problem = say("down")
                }
            }
        }
    }
}

extension Color {
    /// Quieter than the main text, but still easy to read on the sky.
    static let soft = Color.primary.opacity(0.7)
}

/// The same sky as behind the web page.
struct Sky: View {
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        LinearGradient(colors: scheme == .dark
            ? [Color(red: 0.03, green: 0.07, blue: 0.15), Color(red: 0.04, green: 0.12, blue: 0.20), Color(red: 0.11, green: 0.07, blue: 0.18)]
            : [Color(red: 0.78, green: 0.87, blue: 0.98), Color(red: 0.90, green: 0.92, blue: 0.99), Color(red: 0.98, green: 0.91, blue: 0.87)],
            startPoint: .top, endPoint: .bottom)
            .ignoresSafeArea()
    }
}

/// Apple's own Liquid Glass from iOS 26 on, the older frosted look before that.
extension View {
    @ViewBuilder func glass(_ radius: CGFloat) -> some View {
        if #available(iOS 26.0, *) {
            glassEffect(.regular, in: .rect(cornerRadius: radius))
        } else {
            background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: radius, style: .continuous))
        }
    }

    @ViewBuilder func mainButton() -> some View {
        if #available(iOS 26.0, *) {
            buttonStyle(.glassProminent).buttonBorderShape(.capsule).controlSize(.large)
        } else {
            buttonStyle(.borderedProminent).buttonBorderShape(.capsule).controlSize(.large)
        }
    }

    @ViewBuilder func sideButton() -> some View {
        if #available(iOS 26.0, *) {
            buttonStyle(.glass).buttonBorderShape(.capsule).controlSize(.large)
        } else {
            buttonStyle(.bordered).buttonBorderShape(.capsule).controlSize(.large)
        }
    }
}
