"""Starts the app and the page in a real iPhone simulator and takes pictures. Runs on a Mac with Xcode.

    python3 ios/look.py build/ios/simulator/Payload/Skydive.app build/ios/pictures
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "phone"))
from demo.hub import DemoHub  # noqa: E402
from demo.state import Demo  # noqa: E402

APP_ID = "io.github.heckersus667.skydive"


def run(*command: str, check: bool = True, timeout: int = 300) -> str:
    done = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    if check and done.returncode:
        raise SystemExit(f"{' '.join(command)}\n{done.stdout}\n{done.stderr}")
    return done.stdout


def newest_iphone() -> tuple[str, str]:
    """The newest iOS that is there, and on it a normal iPhone."""
    found = json.loads(run("xcrun", "simctl", "list", "devices", "available", "--json"))["devices"]
    systems = {tuple(map(int, name.split("iOS-")[1].split("-"))): devices for name, devices in found.items() if "iOS-" in name and devices}
    for version in sorted(systems, reverse=True):
        phones = [d for d in systems[version] if d["name"].startswith("iPhone")]
        if phones:
            best = next((d for d in phones if d["name"].split()[-1].isdigit()), phones[0])
            return best["udid"], f"{best['name']}, iOS {'.'.join(map(str, version))}"
    raise SystemExit("There is no iPhone simulator.")


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass


def main(app: str, folder: str) -> int:
    pictures = Path(folder)
    pictures.mkdir(parents=True, exist_ok=True)
    hub = DemoHub(ROOT / "skydive" / "gui", demo=Demo(story=True))
    other = ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
    for server in (hub, other):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    tests = pictures.parent / "address-tests"
    run("swiftc", "-swift-version", "5", str(ROOT / "ios/Skydive/Address.swift"), str(ROOT / "ios/tests/main.swift"), "-o", str(tests))
    print(run(str(tests), hub.url, f"http://127.0.0.1:{other.server_port}", "http://127.0.0.1:9").strip())

    phone, name = newest_iphone()
    print(name)
    run("xcrun", "simctl", "boot", phone, check=False)
    run("xcrun", "simctl", "bootstatus", phone, "-b", timeout=600)
    run("xcrun", "simctl", "status_bar", phone, "override", "--time", "9:41", "--batteryLevel", "100", check=False)
    run("xcrun", "simctl", "install", phone, app)

    def shot(what: str) -> None:
        run("xcrun", "simctl", "io", phone, "screenshot", str(pictures / f"{what}.png"))

    def start(*options: str, language: str = "en") -> None:
        run("xcrun", "simctl", "launch", "--terminate-running-process", phone, APP_ID, "-AppleLanguages", f"({language})", *options)

    def look(value: str) -> None:
        run("xcrun", "simctl", "ui", phone, "appearance", value)

    look("light")
    start()
    time.sleep(12)                  # the first start of a fresh simulator is slow
    shot("1-start")
    start("-hub", "demo", language="de")
    time.sleep(3.5)
    shot("2-demo")
    time.sleep(9)                   # by now the story asks for a purchase
    shot("3-demo-asks")
    look("dark")
    start(language="de")
    time.sleep(3)
    shot("4-start-dark")
    start("-hub", "demo")
    time.sleep(13)
    shot("5-demo-asks-dark")
    start("-hub", hub.url)          # a hub at an address: the login must come up
    time.sleep(6)
    shot("6-hub-login")
    start("-hub", "http://127.0.0.1:9")
    time.sleep(4)
    shot("7-hub-down")
    run("xcrun", "simctl", "terminate", phone, APP_ID, check=False)
    look("light")

    # The page in Safari, with the real live line to the pretend hub.
    run("xcrun", "simctl", "openurl", phone, f"{hub.url}/open/{hub.door}")
    time.sleep(15)
    shot("8-safari")
    seen = sorted({f"{method} {path}" for method, path, _ in hub.demo.calls})
    watching = [page.watching for page in hub.open_pages()]
    print("pages with a live line:", watching, "calls:", seen)
    if not any(watching):
        print("WRONG: Safari has no live line to the hub")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
