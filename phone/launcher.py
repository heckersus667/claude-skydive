#!/usr/bin/env python3
"""The skydive command for a-Shell mini on the iPhone. Standard library only.

It opens the page of your hub, checks that the hub answers, and has a demo.
It can not tap inside other apps, and nothing outside the phone can reach it. The hub does that work.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
SAFE_URL = re.compile(r"https?://[A-Za-z0-9.\-]+(:\d{1,5})?(/[A-Za-z0-9._~/\-#]*)?")
LOCAL = re.compile(r"localhost|127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|[a-z0-9-]+\.local")

TEXT = {
    "en": {
        "help": """skydive            open your hub
skydive demo       try the page without a hub
skydive hub        change the address of your hub
skydive check      see if the hub answers
skydive home       how to put it on the Home Screen
skydive setup      the installer page: version, address, demo, delete
skydive update     get the newest version
skydive remove     delete it from this phone""",
        "ask": "Address of your hub (like https://my-hub.example): ",
        "bad": "That is not a web address.",
        "plain": "Only https keeps your password safe outside your own network. This address is not https.",
        "saved": "Saved: {url}", "checking": "Checking {url}",
        "ok": "The hub answers.", "other": "Something answers there, but it is not a Skydive hub.",
        "down": "The hub does not answer: {why}", "open": "Opening the page in your browser.",
        "anyway": "Press return to open it anyway, or type a new address: ",
        "demo": "The demo runs at {url}\nIt runs only while a-Shell is open. Swipe from the left edge to come back here.\nPress return to end the demo.",
        "no_demo": "The demo files are missing. Run: skydive update",
        "setup": "The installer page runs at {url}\nTo come back here, swipe from the left edge. To end it, tap Close in its settings or press Ctrl-C.\nIf no page opens, type: python3 ~/Documents/install.py --text",
        "setup_end": "The installer page is closed.",
        "end": "Demo ended.", "sure": "Delete Skydive from this phone? Type yes: ", "gone": "Deleted.", "kept": "Nothing was deleted.",
        "home": "In Safari: tap Share (on newer iPhones behind the three dots), then Add to Home Screen, then Add.\nFor a button that runs this command: open the Shortcuts app, add the a-Shell action Execute Command,\ntype skydive, and add the shortcut to the Home Screen.",
    },
    "de": {
        "help": """skydive            deinen Hub öffnen
skydive demo       die Seite ohne Hub ausprobieren
skydive hub        die Adresse deines Hubs ändern
skydive check      prüfen, ob der Hub antwortet
skydive home       so kommt es auf den Home-Bildschirm
skydive setup      die Installer-Seite: Version, Adresse, Demo, Löschen
skydive update     die neueste Version holen
skydive remove     von diesem iPhone löschen""",
        "ask": "Adresse deines Hubs (zum Beispiel https://mein-hub.example): ",
        "bad": "Das ist keine Web-Adresse.",
        "plain": "Nur https schützt dein Passwort außerhalb deines eigenen Netzes. Diese Adresse ist nicht https.",
        "saved": "Gespeichert: {url}", "checking": "Prüfe {url}",
        "ok": "Der Hub antwortet.", "other": "Dort antwortet etwas, aber es ist kein Skydive-Hub.",
        "down": "Der Hub antwortet nicht: {why}", "open": "Die Seite öffnet sich in deinem Browser.",
        "anyway": "Return drücken, um sie trotzdem zu öffnen, oder eine neue Adresse eingeben: ",
        "demo": "Die Demo läuft unter {url}\nSie läuft nur, solange a-Shell offen ist. Wische vom linken Rand, um hierher zurückzukommen.\nReturn drücken beendet die Demo.",
        "no_demo": "Die Demo-Dateien fehlen. Führe aus: skydive update",
        "setup": "Die Installer-Seite läuft unter {url}\nZurück hierher kommst du mit einem Wisch vom linken Rand. Zum Beenden tippe in den Einstellungen auf Schließen oder drücke Ctrl-C.\nWenn sich keine Seite öffnet, tippe: python3 ~/Documents/install.py --text",
        "setup_end": "Die Installer-Seite ist geschlossen.",
        "end": "Demo beendet.", "sure": "Skydive von diesem iPhone löschen? Tippe ja: ", "gone": "Gelöscht.", "kept": "Es wurde nichts gelöscht.",
        "home": "In Safari: auf Teilen tippen (auf neueren iPhones hinter den drei Punkten), dann Zum Home-Bildschirm, dann Hinzufügen.\nFür einen Knopf, der diesen Befehl startet: Kurzbefehle-App öffnen, die a-Shell-Aktion Execute Command hinzufügen,\nskydive eintippen und den Kurzbefehl auf den Home-Bildschirm legen.",
    },
}


def documents() -> Path:
    # On the iPhone only Documents, Library and tmp can be written, not the home folder itself.
    # The full path changes when the app is updated, so it is looked up each time and never saved.
    return Path(os.environ.get("SKYDIVE_DOCUMENTS") or Path.home() / "Documents")


def config_file() -> Path:
    return documents() / "claude-skydive" / "hub.json"


def load() -> dict:
    try:
        data = json.loads(config_file().read_text("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(data: dict) -> None:
    file = config_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(data), "utf-8")


def say(key: str, **values) -> str:
    wanted = (os.environ.get("SKYDIVE_LANG") or os.environ.get("LC_ALL") or os.environ.get("LANG") or "en")[:2].lower()
    return TEXT.get(wanted, TEXT["en"])[key].format(**values)


def clean_url(text: str) -> str | None:
    """A full address without anything a command line could misread, or None."""
    text = text.strip().rstrip("/")
    if text and "://" not in text:
        host = text.split("/")[0].split(":")[0]
        text = ("http://" if LOCAL.fullmatch(host) else "https://") + text
    if not SAFE_URL.fullmatch(text):
        return None
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return None
    if not parts.hostname or (port is not None and not 0 < port < 65536):
        return None
    return f"{parts.scheme}://{parts.netloc}"


def ask_address() -> str:
    while True:
        url = clean_url(input(say("ask")))
        if url:
            break
        print(say("bad"))
    if url.startswith("http://") and not LOCAL.fullmatch(urlsplit(url).hostname or ""):
        print(say("plain"))
    save({**load(), "hub": url})
    print(say("saved", url=url))
    return url


class _StayHere(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def check(url: str, timeout: float = 8) -> tuple[str, str]:
    """('ok' | 'other' | 'down', reason). Without a login the hub answers /api/state with 401 and JSON."""
    opener = urllib.request.build_opener(_StayHere, urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    try:
        with opener.open(f"{url}/api/state", timeout=timeout) as answer:
            status, kind = answer.status, answer.headers.get_content_type()
    except urllib.error.HTTPError as error:
        status, kind = error.code, error.headers.get_content_type()
        error.close()
    except (OSError, ValueError) as error:
        return "down", str(getattr(error, "reason", error))
    return ("ok", "") if status in (200, 401) and kind == "application/json" else ("other", str(status))


def in_ashell() -> bool:
    return os.environ.get("TERM_PROGRAM") == "a-Shell" or "/Containers/Data/Application/" in os.environ.get("HOME", "")


def open_page(url: str, inside: bool = False) -> None:
    """inside=True keeps the page in a-Shell, so a program that runs here is not paused by iOS."""
    if not SAFE_URL.fullmatch(url):
        raise ValueError("unsafe address")
    if in_ashell():
        os.system(f"{'internalbrowser' if inside else 'openurl'} {url}")   # commands of a-Shell; the address was checked above
    else:
        webbrowser.open(url)


def open_hub() -> int:
    url = load().get("hub") or ask_address()
    while True:
        print(say("checking", url=url))
        result, why = check(url)
        if result == "ok":
            print(say("ok"))
            break
        print(say(result, why=why))
        other = input(say("anyway")).strip()
        if not other:
            break
        new = clean_url(other)
        if new:
            url = new
            save({**load(), "hub": url})
        else:
            print(say("bad"))
    print(say("open"))
    open_page(url)
    return 0


def gui_folder() -> Path | None:
    for folder in (HERE.parent / "gui", HERE.parent / "skydive" / "gui"):
        if (folder / "index.html").is_file():
            return folder
    return None


def demo(port: int = 8377, wait=input) -> int:
    gui = gui_folder()
    if not gui or not (HERE / "demo" / "scenes.json").is_file():
        print(say("no_demo"))
        return 1
    sys.path.insert(0, str(HERE))
    from demo.hub import DemoHub
    from demo.state import Demo

    pretend = Demo(story=True)
    try:
        hub = DemoHub(gui, port=port, demo=pretend)
    except OSError:
        hub = DemoHub(gui, port=0, demo=pretend)   # the usual port is taken
    threading.Thread(target=hub.serve_forever, daemon=True).start()
    print(say("demo", url=hub.url))
    time.sleep(0.3)
    open_page(f"{hub.url}/open/{hub.door}", inside=True)
    try:
        wait("")
    except (EOFError, KeyboardInterrupt):
        pass
    hub.shutdown()
    hub.server_close()
    print(say("end"))
    return 0


def delete_files() -> None:
    (documents() / "bin" / "skydive").unlink(missing_ok=True)
    shutil.rmtree(documents() / "claude-skydive", ignore_errors=True)


def remove() -> int:
    if input(say("sure")).strip().lower() not in ("yes", "ja"):
        print(say("kept"))
        return 1
    delete_files()
    print(say("gone"))
    return 0


def update() -> int:
    if in_ashell():
        return setup(download=True)
    sys.path.insert(0, str(HERE))
    import install
    return install.main([])


def setup(download: bool = False) -> int:
    sys.path.insert(0, str(HERE))
    import setup_server
    return setup_server.main(download=download)


def main(argv: list[str]) -> int:
    command = argv[0].lower() if argv else "open"
    if command == "open":
        return open_hub()
    if command == "demo":
        return demo()
    if command == "hub":
        url = clean_url(argv[1]) if len(argv) > 1 else None
        if url:
            save({**load(), "hub": url})
            print(say("saved", url=url))
        else:
            ask_address()
        return 0
    if command == "check":
        url = load().get("hub") or ask_address()
        result, why = check(url)
        print(say(result, why=why))
        return 0 if result == "ok" else 1
    if command == "home":
        print(say("home"))
        return 0
    if command == "update":
        return update()
    if command == "setup":
        return setup()
    if command == "remove":
        return remove()
    print(say("help"))
    return 0 if command in ("help", "-h", "--help") else 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (KeyboardInterrupt, EOFError):
        print()
        sys.exit(130)
