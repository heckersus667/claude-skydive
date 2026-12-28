"""The demo inside the iPhone app: the page with ios/demo/demo.js instead of a hub. The app itself is built and looked at on a Mac."""
from __future__ import annotations

import plistlib
import re
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from demo.state import Demo
from devices import IPHONE

ROOT = Path(__file__).resolve().parents[2]
TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg"}
BRIDGE = "window.said = []; window.webkit = {messageHandlers: {skydive: {postMessage: (text) => window.said.push(text)}}};"


@pytest.fixture
def demo(chromium):
    """Serves files the way the app does: /demo/... are the pictures, the rest is the page."""
    contexts, problems = [], []

    class Files(BaseHTTPRequestHandler):
        def do_GET(self):
            file = ROOT / "phone" / self.path[1:] if self.path.startswith("/demo/") else ROOT / "skydive" / "gui" / (self.path[1:] or "index.html")
            if not file.is_file():
                problems.append(f"missing: {self.path}")
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", TYPES[file.suffix])
            self.end_headers()
            self.wfile.write(file.read_bytes())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Files)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def open_page(pace=0.12, language="en-US"):
        context = chromium.new_context(viewport=IPHONE, device_scale_factor=2, is_mobile=True, has_touch=True, locale=language, service_workers="block")
        contexts.append(context)
        context.add_init_script(f"if (location.host) {{ window.skydivePace = {pace}; {BRIDGE}\n{(ROOT / 'ios/demo/demo.js').read_text('utf-8')}\n}}")
        page = context.new_page()
        page.set_default_timeout(6000)
        page.on("pageerror", lambda error: problems.append(str(error)))
        page.on("console", lambda m: problems.append(m.text) if m.type == "error" and "Failed to load" not in m.text else None)
        page.goto(f"http://127.0.0.1:{server.server_port}/")
        page.wait_for_selector(".stage-box:not(.empty)")
        return page
    yield open_page
    for context in contexts:
        context.close()
    server.shutdown()
    server.server_close()
    assert problems == []


ASK = """async ([method, path, body]) => {
  const answer = await fetch(path, {method, body: body === null ? undefined : JSON.stringify(body)});
  return [answer.status, await answer.json()];
}"""


def ask(page, method, path, body=None):
    return page.evaluate(ASK, [method, path, body])


def pilot_did(page):
    """Oldest first."""
    return page.evaluate("import('/js/store.js').then(({store}) => store.events.filter((e) => e.who === 'pilot').map((e) => e.text).reverse())")


def test_the_story_asks_before_it_buys(demo):
    page = demo()
    page.wait_for_selector("text=Is this OK")
    page.click("button:has-text('Allow') >> nth=-1")
    page.wait_for_timeout(400)
    status, state = ask(page, "GET", "/api/state")
    assert status == 200 and state["approvals"] == [] and state["claude"]["connected"] is True
    page.click("[data-tab=activity]")
    page.wait_for_selector("#tab-activity >> text=Said yes")
    assert pilot_did(page) == ['Tap "Trail Shop"', 'Tap "Buy now"']


def test_no_means_no(demo):
    page = demo()
    page.wait_for_selector("text=Is this OK")
    page.click("button:has-text('Deny') >> nth=-1")
    page.click("[data-tab=activity]")
    page.wait_for_selector("#tab-activity >> text=Said no")
    assert pilot_did(page) == ['Tap "Trail Shop"']                            # the shop was opened, nothing was bought
    assert not any(s["busy"] for s in ask(page, "GET", "/api/state")[1]["screens"])


def test_stop_ends_running_work(demo):
    page = demo()
    page.wait_for_selector("text=Is this OK")
    page.evaluate("window.done = fetch('/api/stop', {method: 'POST', body: '{}'})")
    page.wait_for_timeout(300)
    state = ask(page, "GET", "/api/state")[1]
    assert state["stopped"] and state["approvals"] == [] and not any(s["busy"] for s in state["screens"])
    assert ask(page, "POST", "/api/fly", {"screen": "desktop", "steps": ["open notes"]})[0] == 409
    assert ask(page, "POST", "/api/resume", {})[0] == 200
    assert ask(page, "POST", "/api/fly", {"screen": "desktop", "steps": ["open notes"]})[1]["status"] == "done"


def shape(value):
    if isinstance(value, dict):
        return {key: shape(inner) for key, inner in value.items()}
    return [shape(value[0])] if isinstance(value, list) and value else type(value).__name__.replace("int", "number").replace("float", "number")


def test_it_answers_like_the_other_demo(demo):
    """The same questions to both. One of them runs in Python, one in the page."""
    page, other = demo(pace=0.02), Demo(step_seconds=0.01, pair_seconds=0.01)
    assert shape(ask(page, "GET", "/api/state")[1]) | {"claude": 0} == shape(other.state()) | {"claude": 0}
    page.evaluate(ASK, ["POST", "/api/resume", {}])
    for steps in (["open notes"], ["open notes", "do a somersault"], ["dance"]):
        mine, theirs = ask(page, "POST", "/api/fly", {"screen": "desktop", "steps": steps})[1], Demo(step_seconds=0.01).fly("desktop", steps)
        assert mine == theirs
        ask(page, "POST", "/api/act", {"screen": "desktop", "action": {"action": "open", "text": "home"}})
    assert shape(ask(page, "POST", "/api/pair", {"kind": "iphone", "name": "Mine"})[1]) == shape(other.pair("iphone", "Mine", "https://demo.example"))
    page.wait_for_timeout(400)
    assert [s["name"] for s in ask(page, "GET", "/api/state")[1]["screens"]] == ["Cloud browser", "Office PC", "Mine"]
    made = ask(page, "POST", "/api/screens", {"kind": "browser", "name": "Second"})[1]["id"]
    assert ask(page, "DELETE", f"/api/screens/{made}") == [200, {"ok": True}]
    for method, path, body, status in (("DELETE", "/api/screens/nothing", None, 404), ("POST", "/api/approvals/nothing", {"allow": True}, 409), ("POST", "/api/settings", {"mode": "wild"}, 400),
                                       ("POST", "/api/act", {"screen": "desktop", "action": {"action": "explode"}}, 400), ("GET", "/api/nothing", None, 404), ("POST", "/api/fly", {"screen": "desktop"}, 400)):
        assert ask(page, method, path, body)[0] == status, path


def test_the_way_back_to_the_start_screen(demo):
    page = demo(language="de-DE")
    page.click("[data-tab=settings]")
    assert page.locator("text=a-Shell mini").count() == 0          # the app has no use for these rows
    page.click("text=Demo beenden")
    assert page.evaluate("window.said") == ["leave"]


def test_a_real_hub_in_the_app_offers_its_address(phone):
    page = phone(setup=BRIDGE)
    page.evaluate("import('/js/store.js').then(({store, update}) => update({hub: {...store.hub, version: '0.1.0'}}))")
    page.click("[data-tab=settings]")
    assert page.locator("#tab-settings >> text=a-Shell mini").count() == 0
    assert page.locator("#tab-settings .row-title").count() > 2


def test_the_pictures_and_the_settings_of_the_app():
    info = plistlib.loads((ROOT / "ios/Info.plist").read_bytes())
    assert "NSAllowsArbitraryLoads" not in info["NSAppTransportSecurity"]
    assert not [key for key in info if key.startswith("NS") and key not in ("NSAppTransportSecurity", "NSLocalNetworkUsageDescription")]   # no camera, no microphone, no contacts
    width, height, _, colour = struct.unpack(">IIBB", (ROOT / "ios/Assets.xcassets/AppIcon.appiconset/icon.png").read_bytes()[16:26])
    assert (width, height, colour) == (1024, 1024, 2)              # iOS takes no see-through icon
    words = (ROOT / "ios/Skydive/Words.swift").read_text("utf-8")
    known = set(re.findall(r'^    "([\w.]+)": \(', words, re.M))
    used = set(re.findall(r'say\("([\w.]+)"\)', "".join(f.read_text("utf-8") for f in (ROOT / "ios/Skydive").glob("*.swift"))))
    assert used <= known, used - known
