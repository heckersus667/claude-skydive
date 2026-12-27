"""The page together with the real hub and a real cloud browser. Skipped when the hub's packages are missing."""
from __future__ import annotations

import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from devices import IPHONE
from test_page import at, tab, wait_until

uvicorn = pytest.importorskip("uvicorn")
pytest.importorskip("mcp")
config = pytest.importorskip("skydive.hub.config")

PASSWORD = "a long owner password"
SHOP = b"""<!doctype html><meta name="viewport" content="width=device-width"><title>Shop</title><body style="margin:0;font:20px sans-serif">
<button style="position:absolute;left:40px;top:100px;width:300px;height:100px" onclick="this.textContent='Tapped'">Hello</button>
<button style="position:absolute;left:40px;top:300px;width:300px;height:100px;border:0;background:#00aa77" onclick="document.title=this.textContent='Bought'">Buy now</button>
<input style="position:absolute;left:40px;top:500px;width:300px;height:60px" aria-label="Note">
<div style="height:3000px"></div>"""


class Shop(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(SHOP)))
        self.end_headers()
        self.wfile.write(SHOP)

    def log_message(self, *args):
        pass


@pytest.fixture
def real(tmp_path):
    from skydive.hub.app import make_app
    from skydive.pilot import make_pilot

    shop = ThreadingHTTPServer(("127.0.0.1", 0), Shop)
    threading.Thread(target=shop.serve_forever, daemon=True).start()
    address = f"127.0.0.1:{shop.server_port}"
    chromium = os.environ.get("CHROMIUM") or ("/opt/pw-browsers/chromium" if os.path.exists("/opt/pw-browsers/chromium") else None)
    settings = config.Config(password=PASSWORD, data=tmp_path, chromium=chromium, allow_addresses=frozenset({address}))
    app = make_app(settings, make_pilot("fake"))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    wait_until(lambda: server.started, 15)
    server.url = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.hub, server.shop = app.state.hub, f"http://{address}/"
    yield server
    server.should_exit = True
    thread.join(15)
    shop.shutdown()


def buttons(real):
    slot = next(iter(real.hub.slots.values()))
    return [e.label for e in slot.frame.elements] if slot.frame else []


def middle(real, label):
    """Where a control is, in thousandths of the screen, as the hub reports it."""
    box = next(e.box for e in next(iter(real.hub.slots.values())).frame.elements if e.label == label)
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def test_the_whole_way(chromium, real, shot):
    context = chromium.new_context(viewport=IPHONE, device_scale_factor=2, is_mobile=True, has_touch=True, locale="en-US")
    page = context.new_page()
    page.set_default_timeout(20000)
    problems = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.goto(real.url)
    page.fill("#password", PASSWORD)
    page.click("#login button")

    # Add a cloud browser and see it.
    page.click("text=Add a screen")
    page.click(".group .row:has-text('Cloud browser')")
    page.fill("#url", real.shop)
    page.click("text=Add browser")
    page.wait_for_selector(".stage-box:not(.empty)")
    wait_until(lambda: "Hello" in buttons(real), 20)

    # The owner's own touch lands on the button.
    page.touchscreen.tap(*at(page, *middle(real, "Hello")))
    wait_until(lambda: "Tapped" in buttons(real), 20)
    shot(page, "real-hub-fly")

    # The pilot wants to buy: the hub asks, the page shows it, a no keeps it from happening.
    page.fill("#say", "tap Buy now")
    page.click(".go")
    page.wait_for_selector(".approval .primary:enabled")
    page.wait_for_selector(".approval canvas:visible")
    # The picture in the question shows the very button it is about.
    green = page.evaluate("""() => {
      const canvas = document.querySelector('.approval canvas');
      const { data } = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height);
      let n = 0;
      for (let i = 0; i < data.length; i += 4) n += data[i] < 60 && data[i + 1] > 140 && data[i + 2] > 80 && data[i + 2] < 150;
      return n * 4 / data.length;
    }""")
    assert green > 0.05
    shot(page, "real-hub-approval")
    page.click(".approval button:has-text('Deny')")
    page.wait_for_selector(".approval", state="detached")
    page.wait_for_selector("#toast:has-text('You said no')")
    time.sleep(1)
    assert "Bought" not in buttons(real)

    # A yes lets it happen once.
    page.wait_for_selector(".badge:has-text('Live')")
    page.fill("#say", "tap Buy now")
    page.click(".go")
    page.wait_for_selector(".approval .primary:enabled")
    page.click(".approval button:has-text('Allow')")
    wait_until(lambda: "Bought" in buttons(real), 20)

    # Typed text reaches the page but not the activity list.
    page.touchscreen.tap(*at(page, *middle(real, "Note")))
    page.click("[role=radio]:has-text('Type')")
    page.fill("#say", "very private")
    page.click(".go")
    page.wait_for_selector(".recent >> text=/12 characters/")
    assert "very private" not in str(list(real.hub.events))

    # Stop and go on.
    page.click(".stop")
    page.wait_for_selector(".banner.stopped")
    assert real.hub.stopped
    page.click(".banner >> text=Resume")
    wait_until(lambda: not real.hub.stopped)

    # Connecting Claude, pairing, settings.
    tab(page, "settings")
    page.click("[role=radio]:has-text('Auto')")
    wait_until(lambda: real.hub.mode == "auto")
    page.click(".row:has(.row-title:text-is('Claude'))")
    page.wait_for_selector(".copy-value:has-text('/mcp')")
    page.click(".sheet-head .round")
    tab(page, "screens")
    page.click(".group .row:has(.row-title:text-is('PC or Mac'))")
    page.click("text=Get a code")
    page.wait_for_selector(".copy-value:has-text('skydive.host')")
    shot(page, "real-hub-pair")
    page.click(".sheet-head .round")
    page.click(".card .square")
    page.click(".sheet >> text=Remove")
    page.click(".answers >> text=Remove")
    page.wait_for_selector("text=No screens yet")
    context.close()
    assert problems == []
