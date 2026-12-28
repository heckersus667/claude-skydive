// Runs on the Mac that builds the app:  swiftc Skydive/Address.swift tests/main.swift
import Foundation

var wrong = 0
func expect(_ text: String, _ result: Address.Result) {
    let got = Address.clean(text)
    if got != result { wrong += 1; print("WRONG: \(text) -> \(got), expected \(result)") }
}
func good(_ text: String, _ url: String) { expect(text, .good(URL(string: url)!)) }

good("my-hub.example", "https://my-hub.example")
good("  https://My-Hub.example/  ", "https://my-hub.example")
good("https://my-hub.example:8443/some/page?x=1#y", "https://my-hub.example:8443")
good("name-8377.app.github.dev", "https://name-8377.app.github.dev")
good("192.168.1.5:8377", "http://192.168.1.5:8377")
good("http://mac.local:8377", "http://mac.local:8377")
good("localhost:8377", "http://localhost:8377")
for text in ["", "   ", "hello world", "https://", "ftp://my-hub.example", "javascript://x", "file:///etc/passwd", "https://user:secret@my-hub.example",
             "https://my-hub.example:0", "https://my-hub.example:99999", "https://my-hub.example@evil.example"] { expect(text, .bad) }
for text in ["http://my-hub.example", "http://8.8.8.8", "http://192.168.1.5.evil.example", "http://localhost.evil.example", "http://1192.168.1.5"] { expect(text, .plain) }

func same(_ one: String, _ two: String, _ yes: Bool) {
    if Address.sameSite(URL(string: one)!, URL(string: two)!) != yes { wrong += 1; print("WRONG: \(one) and \(two)") }
}
same("https://a.example/x", "https://A.example:443/", true)
same("https://a.example", "http://a.example", false)
same("https://a.example", "https://a.example:444", false)
same("https://a.example", "https://b.a.example", false)
same("skydive-demo://app/", "skydive-demo://app/js/main.js", true)
same("skydive-demo://app/", "https://app/", false)

/// The same questions the start screen asks. The addresses come from the check script.
let addresses = CommandLine.arguments.dropFirst()
if addresses.count == 3 {
    for (address, expected) in zip(addresses, [Address.Answer.hub, .other, .down]) {
        let got = await Address.check(URL(string: address)!)
        if got != expected { wrong += 1; print("WRONG: \(address) -> \(got), expected \(expected)") }
    }
}
print(wrong == 0 ? "addresses: all right" : "addresses: \(wrong) wrong")
exit(wrong == 0 ? 0 : 1)
