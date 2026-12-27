"""The rules that decide when the owner has to agree first.

The hub calls check() before every step that Claude or the pilot wants to do. It looks at what the
step would hit, not at what Claude says about it. When it can not tell, it asks.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .types import Action


@dataclass(frozen=True)
class Target:
    """What an action would hit."""
    label: str = ""
    role: str = ""
    secret: bool = False
    context: str = ""       # text around it: the dialog, or the form it belongs to
    readable: bool = True   # False: the screen can not say what is there


@dataclass(frozen=True)
class Verdict:
    ask: bool
    kind: str = ""
    why: str = ""


ALLOW = Verdict(False)

# These ask in "auto" mode too.
ALWAYS = ("buy", "sign_in", "secret", "terminal", "blind")

WHY = {
    "buy": "This looks like buying or paying.",
    "sign_in": "This looks like signing in or making an account.",
    "secret": "This types into a password or secret field.",
    "terminal": "This opens a program that can run commands.",
    "send": "This looks like sending or posting something.",
    "delete": "This looks like deleting something.",
    "install": "This looks like installing something.",
    "settings": "This looks like an account or security setting.",
    "unreadable": "The hub can not read what is at that place.",
    "blind": "This screen does not tell the hub what is on it.",
}

# Words per kind, in English, German, French, Spanish, Italian, Portuguese and Dutch.
# \b marks a whole word; words without it also match inside German compounds.
_WORDS = {
    "buy": r"""\bbuy\b|\bpay\b|\bpay(ment|pal)\b|purchase|check ?-?out|place (your )?order|\border now|subscribe|\bdonate|add card
        |apple pay|google pay|slide to pay|double click to pay|start (free )?trial|upgrade to|\bbid\b|transfer money|send money
        |kaufen|bezahl|\bzahlen|zahlungspflichtig|bestellen|zur kasse|abonnieren|abo abschlie|\bspenden|ueberweis|überweis
        |acheter|\bpayer|commander|\bcomprar|\bpagar|acquista|\bpaga\b|\bordina\b|\bkopen|betalen|afrekenen""",
    "sign_in": r"""\bsign ?-?in\b|\blog ?-?in\b|\blogon\b|\bsign ?-?up\b|create (an )?account|continue with (google|apple|facebook|microsoft)
        |sign in with|use passkey|\banmelden|einloggen|registrieren|konto erstellen|weiter mit (google|apple|facebook|microsoft)
        |mit (google|apple) anmelden|se connecter|connexion|s'inscrire|iniciar sesi|registrarse|\baccedi\b|iscriviti|\bentrar\b|inloggen""",
    "delete": r"""\bdelete|\berase|\bremove\b|\bdiscard|empty (the )?(trash|bin)|move to (trash|bin)|\bwipe\b|factory reset|\breset all
        |unsubscribe|\btrash\b|löschen|loeschen|entfernen|verwerfen|papierkorb|zurücksetzen|\bkündigen|supprimer|effacer
        |eliminar|\bborrar|elimina\b|cancella\b|apagar|excluir|verwijder""",
    "install": r"""\binstall|update now|download and install|allow from this source|trust this developer|add to chrome|get app
        |installieren|jetzt aktualisieren|instal(ar|la)|installeren""",
    "settings": r"""password|passcode|passwort|kennwort|two-?factor|\b2fa\b|zwei-?faktor|passkey|recovery (key|code|email)
        |security (key|settings)|account settings|sicherheit|kontoeinstellungen|face id|touch id|developer mode|entwicklermodus
        |change (e-?mail|phone)|e-?mail ändern|log ?out (of )?all|remote management|mot de passe|contraseña|wachtwoord|\bvpn\b
        |allow (paste|full access|tracking)|trust this computer|diesem computer vertrauen""",
    "send": r"""\bsend\b|\bpublish\b|\btweet\b|\breply all\b|\bshare now\b|post now|post comment|\bsubmit\b|\bcall\b|facetime
        |\bsenden\b|abschicken|absenden|veröffentlichen|\bposten\b|\bantworten\b|\bteilen\b|anrufen|\benvoyer|publier|\benviar\b
        |publicar|\binvia\b|pubblica|verstuur|versturen|verzenden""",
}
# Too common in longer texts, so they only count as the whole name of a button.
_WHOLE = {
    "send": r"(post|share|reply|repost|comment|forward|antworten|weiterleiten|kommentieren|partager|compartir|publiceren|plaatsen)",
    "buy": r"(order|get|subscribe|abo|bestellung aufgeben|jetzt kaufen|[€$£]\s?\d+([.,]\d+)?|\d+([.,]\d+)?\s?[€$£])",
    "sign_in": r"(register|join|join now|anmeldung|registrierung|login)",
    "install": r"(get|laden|obtenir|obtener|ottieni)",
}
_KINDS = {kind: re.compile(re.sub(r"\s*\n\s*", "", words), re.I) for kind, words in _WORDS.items()}
_NAMES = {kind: re.compile(words, re.I) for kind, words in _WHOLE.items()}

# "OK" says nothing by itself, so the text around it decides.
_PLAIN_YES = re.compile(
    r"(ok(ay)?|yes|confirm|continue|next|done|allow|agree|accept|proceed|finish|save|apply|go|start|i agree|agree and continue"
    r"|ja|weiter|bestätigen|fortfahren|fertig|erlauben|zustimmen|akzeptieren|speichern|übernehmen|oui|confirmer|continuer|sí|si"
    r"|confirmar|continuar|conferma|continua|bevestigen|doorgaan|→|✓|✔|➤|➡|▶)[.!]?", re.I)
_BACK_OUT = re.compile(r"(cancel|no|not now|close|back|keep|dismiss|later|abbrechen|nein|nicht jetzt|schließen|zurück|später|annuler|non|cancelar|annulla|annuleren|×|✕|x)[.!]?", re.I)

_TERMINALS = re.compile(r"\b(terminal|iterm2?|konsole|xterm|gnome-terminal|kitty|alacritty|wezterm|cmd(\.exe)?|command prompt|eingabeaufforderung|powershell|pwsh|windows terminal|wt|run|ausführen|script editor|skripteditor|shortcuts|kurzbefehle|a-shell|ish|regedit|registry editor)\b", re.I)
_TEXT_ROLES = ("textbox", "searchbox", "text_field", "textfield", "text field", "textarea", "edit", "input", "secure")
_SEARCH = re.compile(r"\b(search|find|suche|suchen|recherch|buscar|cerca|zoek)", re.I)
_PASSWORD = re.compile(r"password|passcode|passwort|kennwort|mot de passe|contraseña|wachtwoord|\bpin\b|\bcvv\b|\bcvc\b|card number|kartennummer", re.I)
_CHOICES = ("switch", "checkbox", "toggle", "radio")
# Things that do something when they are pressed. Without a name nobody can say what.
_PRESSED = re.compile(r"button|link|menu|cell|image|icon|tab|option|control", re.I)


# Characters that take no room but would split a word: soft hyphens (common in long German words), joiners,
# direction marks (all of these are category Cf) and a few that count as letters or accents.
_UNSEEN = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u3164\ufe00-\ufe0f\uffa0]")
# Cyrillic and Greek letters that look like Latin ones.
_LOOKALIKES = str.maketrans(
    "АВЕЅІЈКМНОРСТУХаеѕіјорсухԁԛԝһӏ" "ΑΒΕΖΗΙΚΜΝΟΡΤΥΧοαικνρυ" "ıɡ",
    "ABESIJKMHOPCTYXaesijopcyxdqwhl" "ABEZHIKMNOPTYXoaikvpu" "ig")


def _clean(text: str) -> str:
    """The text as a person sees it, without characters that can not be seen."""
    text = _UNSEEN.sub("", unicodedata.normalize("NFKC", text or "")).replace("\u2019", "'")
    return " ".join("".join(c for c in text if unicodedata.category(c) != "Cf").split())


def _readings(text: str) -> list[str]:
    """Every way the text may be meant. More readings can only add a reason to ask."""
    clean = _clean(text)
    readings = [clean, clean.translate(_LOOKALIKES)]
    if "\u202e" in (text or ""):  # shown from right to left
        readings.append(clean[::-1])
    return list(dict.fromkeys(readings))


def risky(text: str, *, name: bool = False) -> str | None:
    """The kind of risk a text points to. name: the text is the name of a button."""
    readings = _readings(text)
    for kind, words in _KINDS.items():
        if any(words.search(reading) for reading in readings):
            return kind
        if name and kind in _NAMES and any(_NAMES[kind].fullmatch(reading) for reading in readings):
            return kind
    return None


def is_text_field(role: str) -> bool:
    return any(part in role.lower() for part in _TEXT_ROLES)


def looks_like_card(text: str) -> bool:
    """A 13 to 19 digit number with a valid check digit."""
    digits = re.sub(r"[ -]", "", text.strip())
    if not re.fullmatch(r"\d{13,19}", digits):
        return False
    total = 0
    for place, digit in enumerate(reversed(digits)):
        value = int(digit) * (1 + place % 2)
        total += value - 9 if value > 9 else value
    return total % 10 == 0


def _unreadable(target: Target, hint: str) -> str:
    """The hub can not tell what is at that place, so it asks. The words on the rest of the screen may say why.

    "blind" means that the screen reports nothing at all. Then a Buy button could be anywhere, so it asks in
    "auto" mode too.
    """
    return risky(target.context) or risky(hint) or ("unreadable" if target.context else "blind")


def _press(target: Target, hint: str) -> str | None:
    """The risk of pressing this control."""
    label = _clean(target.label)
    if not target.readable:
        return _unreadable(target, hint)
    if is_text_field(target.role):
        return None  # a tap only puts the cursor there
    if (not label or label.startswith("(no name)")) and _PRESSED.search(target.role) and target.role.lower() not in _CHOICES:
        return risky(label) or _unreadable(target, hint)
    if _BACK_OUT.fullmatch(label):
        return None
    found = risky(target.label, name=True)
    if found:
        return found
    if not label or _PLAIN_YES.fullmatch(label) or target.role.lower() in _CHOICES:
        return risky(target.context) or (None if label or target.context else risky(hint))
    return None


def _enter(target: Target, hint: str, strong: bool) -> str | None:
    """The risk of the Enter key: it can send a form or a message."""
    if strong:
        return "send"
    if not target.readable:
        return _unreadable(target, hint)
    if "search" in target.role.lower() or _SEARCH.search(target.label):
        return None
    return risky(target.label, name=True) or risky(target.context)


def _risk(action: Action, target: Target, hint: str) -> str | None:
    kind = action.action
    if kind in ("tap", "double_tap", "long_press", "drag"):
        return _press(target, hint)
    if kind == "type":
        text = action.text or ""
        if target.secret:
            return "secret"
        if looks_like_card(text):
            return "buy"
        if "\n" in text or "\r" in text:
            return _enter(target, hint, False)
        if not target.readable:  # typing alone does little, but the field could be a password field
            return "secret" if _PASSWORD.search(target.context) else None if target.context else "blind"
        return None
    if kind == "key":
        name = (action.text or "").lower().replace(" ", "")
        parts = [part for part in name.split("+") if part]
        last = parts[-1] if parts else ""
        if last in ("enter", "return"):
            return _enter(target, hint, any(part in ("ctrl", "control", "cmd", "command", "meta") for part in parts[:-1]))
        if last in ("space", "spacebar") and not is_text_field(target.role):
            return _press(target, hint) if target.readable else None
        if last in ("delete", "del", "backspace") and not is_text_field(target.role):
            return "delete" if len(parts) > 1 or not target.readable else None
        if name in ("cmd+r", "win+r", "windows+r", "meta+r", "super+r", "win+x", "ctrl+alt+t"):
            return "terminal"  # the Run box and terminal shortcuts
        return None
    if kind == "open":
        text = action.text or ""
        return "terminal" if "://" not in text and "." not in text and _TERMINALS.search(text) else None
    return None


def check(action: Action, target: Target, *, mode: str, hint: str = "") -> Verdict:
    """mode "ask": ask for every risky step. mode "auto": ask only for the kinds in ALWAYS.

    hint is the plain step the pilot is working on. It only counts when the screen itself says nothing.
    """
    kind = _risk(action, target, hint)
    if kind is None or (mode == "auto" and kind not in ALWAYS):
        return ALLOW
    return Verdict(True, kind, WHY[kind])


# --- what may be written down -------------------------------------------------------------

_QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|„[^“”]*[“”]|«[^»]*»|(?<!\w)'[^']*'(?!\w)|‘[^’]*’")
_TYPING = re.compile(r"\b(type|enter|write|fill|input|paste|answer|reply|say|password|code|pin|tipp|schreib|eingeb|gib|füll|antwort|passwort)", re.I)


def public_step(step: str) -> str:
    """A step as it may appear in events. Steps often hold the text to type, so that part is left out."""
    if _TYPING.search(step):
        return f"a typing step ({len(step)} characters)"
    return _QUOTED.sub(lambda found: f"({len(found.group()) - 2} characters)", step)[:160]


def describe(action: Action, target: Target | None = None) -> str:
    """One action in plain words, without typed text."""
    label = _clean(target.label)[:60] if target else ""
    place = f' "{label}"' if label else (f" at {action.x}, {action.y}" if action.x is not None else "")
    text = action.text or ""
    match action.action:
        case "tap":
            return f"Tap{place}"
        case "double_tap":
            return f"Double tap{place}"
        case "long_press":
            return f"Long press{place}"
        case "right_click":
            return f"Right click{place}"
        case "type":
            return f"Type {len(text)} characters" + (f" into{place}" if place else "")
        case "key":
            # A single character is typed text, not a key name.
            return "Press a character key" if len(text) == 1 else f"Press {text[:30]}"
        case "scroll":
            way = "down" if action.dy > 0 else "up" if action.dy < 0 else "right" if action.dx > 0 else "left"
            return f"Scroll {way}"
        case "drag":
            return f"Drag from {action.x}, {action.y} to {action.x2}, {action.y2}"
        case "open":
            return "Open " + re.sub(r"//[^/@]*@", "//", text.split("?")[0].split("#")[0])[:120]
        case "wait":
            return "Wait"
    return action.action.capitalize()
