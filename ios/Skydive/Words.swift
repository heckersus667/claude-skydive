// All texts of the native screens, in English and German.
import Foundation

private let german = Locale.preferredLanguages.first?.hasPrefix("de") ?? false

private let words: [String: (en: String, de: String)] = [
    "lead": ("Watch and steer the screens that Claude uses.", "Sieh und steuere die Bildschirme, die Claude benutzt."),
    "address": ("Address of your hub", "Adresse deines Hubs"),
    "connect": ("Connect", "Verbinden"),
    "checking": ("Checking", "Wird geprüft"),
    "demo": ("Try the demo", "Demo ausprobieren"),
    "demo.note": ("The demo runs only on this iPhone. Nothing in it is real.", "Die Demo läuft nur auf diesem iPhone. Nichts darin ist echt."),
    "limits": ("This app shows your hub. It cannot tap inside other apps on this iPhone.", "Diese App zeigt deinen Hub. In anderen Apps auf diesem iPhone kann sie nicht tippen."),
    "bad": ("That is not a web address.", "Das ist keine Web-Adresse."),
    "plain": ("Use an https address. Over http your password can be read on the way.", "Nimm eine https-Adresse. Über http kann dein Passwort unterwegs mitgelesen werden."),
    "down": ("The hub does not answer. Is it running?", "Der Hub antwortet nicht. Läuft er?"),
    "other": ("Something answers there, but it is not a Skydive hub.", "Dort antwortet etwas, aber es ist kein Skydive-Hub."),
    "again": ("Try again", "Noch einmal versuchen"),
    "change": ("Change the address", "Adresse ändern"),
]

func say(_ key: String) -> String {
    guard let word = words[key] else { return key }
    return german ? word.de : word.en
}
