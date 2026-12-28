"""Starts the app and the page in a real iPhone simulator and takes pictures. Runs on a Mac with Xcode.

    python3 ios/look.py build/ios/simulator/Payload/Skydive.app build/ios/pictures
"""
from __future__ import annotations

import json
import re
import socket
import subprocess
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "phone"))
sys.path.insert(0, str(ROOT / "tests" / "gui"))
from demo.hub import DemoHub, Handler  # noqa: E402
from demo.state import Demo  # noqa: E402

APP_ID = "io.github.heckersus667.skydive"
LAYOUT = re.search(r'^CHECK = """(.*?)"""', (ROOT / "tests/gui/test_layout.py").read_text("utf-8"), re.M | re.S).group(1)   # the same check as in Chromium

# Runs in Safari next to the page: opens every tab, looks for cut or covered things, and sends what it finds to the hub.
MEASURE = """
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
const check = %s;
const box = (what) => { const r = document.querySelector(what).getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map((n) => Math.round(n * 10) / 10); };
const found = { window: [innerWidth, innerHeight], agent: navigator.userAgent, problems: {} };
try {
  // The simulator is slow: wait until the live picture is really drawn, at most half a minute.
  const drawn = () => { const p = document.querySelector(".stage-box:not(.empty) .picture"); return p && p.width > 16 && p.getBoundingClientRect().height > 0; };
  for (let i = 0; i < 300 && !drawn(); i++) await sleep(100);
  found.opened_with = location.hash;
  document.querySelector("[data-tab=fly]").click();
  await sleep(800);
  for (const what of [".viewer", ".stage-box", ".stage-view", ".picture", ".tabs"]) found[what] = box(what);
  if (!found[".viewer"][3]) found.problems.fly = "the live picture is not there";
  if (Math.abs(found[".viewer"][3] - found[".picture"][3]) > 2) found.problems.picture = "black edges";
  for (const tab of ["screens", "activity", "settings", "fly"]) {
    document.querySelector(`[data-tab=${tab}]`).click();
    await sleep(500);
    const problems = check();
    if (problems && Object.keys(problems).length) found.problems[tab] = problems;
  }
} catch (error) { found.error = String(error); }
await fetch("/measured", { method: "POST", body: JSON.stringify(found) });
""" % LAYOUT.strip()
measured: list[dict] = []
opened: list[float] = []


class Measuring(Handler):
    """The pretend hub, with the measuring script in the page."""

    def file(self, path: str) -> None:
        if path == "/":
            page = (ROOT / "skydive/gui/index.html").read_text("utf-8").replace("</head>", '<script type="module" src="/measure.js"></script></head>')
            return self.send(200, page.encode(), "text/html", {})
        if path == "/measure.js":
            opened.append(round(time.monotonic(), 1))
            return self.send(200, MEASURE.encode(), "text/javascript", {})
        return super().file(path)

    def do_POST(self) -> None:
        if self.path != "/measured":
            return super().do_POST()
        measured.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.json({"ok": True})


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
    hub = DemoHub(ROOT / "skydive" / "gui", demo=Demo())
    hub.RequestHandlerClass = Measuring
    with socket.socket() as free:        # an address where nobody answers
        free.bind(("127.0.0.1", 0))
        nobody = f"http://127.0.0.1:{free.getsockname()[1]}"
    other = ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
    for server in (hub, other):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    tests = pictures.parent / "address-tests"
    run("swiftc", "-swift-version", "5", str(ROOT / "ios/Skydive/Address.swift"), str(ROOT / "ios/tests/main.swift"), "-o", str(tests))
    print(run(str(tests), hub.url, f"http://127.0.0.1:{other.server_port}", nobody).strip())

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
    time.sleep(5.5)
    shot("2-demo")
    time.sleep(7)                   # by now the story asks for a purchase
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
    start("-hub", nobody)
    time.sleep(4)
    shot("7-hub-down")
    run("xcrun", "simctl", "terminate", phone, APP_ID, check=False)
    look("light")

    # The page in Safari, with the real live line to the pretend hub.
    run("xcrun", "simctl", "openurl", phone, f"{hub.url}/open/{hub.door}")
    for _ in range(60):
        if measured:
            break
        time.sleep(1)
    shot("8-safari")
    print("the page was opened at (seconds):", opened)
    print("measured in Safari:", json.dumps(measured, indent=1))
    seen = sorted({f"{method} {path}" for method, path, _ in hub.demo.calls})
    watching = [page.watching for page in hub.open_pages()]
    print("pages with a live line:", watching, "calls:", seen)
    if not any(watching):
        print("WRONG: Safari has no live line to the hub")
        return 1
    if not measured or measured[0].get("error") or measured[0]["problems"]:
        print("WRONG: the layout in Safari")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
