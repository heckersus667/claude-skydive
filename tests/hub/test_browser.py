"""The cloud browser: real Chromium on a local test page, first alone and then through the hub."""
import http.server
import io
import threading
from functools import partial
from pathlib import Path

import pytest
from PIL import Image, ImageChops

from helpers import CHROMIUM, middle, tap
from skydive.hub.core import NeedApproval
from skydive.hub.flight import act, fly
from skydive.safety import check
from skydive.screens import ScreenError
from skydive.screens.browser import BrowserScreen
from skydive.screens.netguard import Blocked, GuardProxy, is_private
from skydive.types import Action

PAGES = Path(__file__).parent / "pages"
pytestmark = pytest.mark.skipif(not Path(CHROMIUM).exists(), reason="no Chromium here")


class Server(http.server.ThreadingHTTPServer):
    """Serves the test pages. /away sends the browser to another address."""

    def __init__(self, away: str = ""):
        self.hits, self.away = [], away
        outer = self

        class Pages(http.server.SimpleHTTPRequestHandler):
            def do_GET(self):
                outer.hits.append(self.path)
                if self.path == "/away":
                    self.send_response(302)
                    self.send_header("Location", outer.away)
                    self.end_headers()
                else:
                    super().do_GET()

            def log_message(self, *args):
                pass

        super().__init__(("127.0.0.1", 0), partial(Pages, directory=str(PAGES)))
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def place(self) -> str:
        return f"127.0.0.1:{self.server_address[1]}"


@pytest.fixture
def private():
    """A server that stands for something private next to the hub. The browser must never reach it."""
    server = Server()
    yield server
    server.shutdown()


@pytest.fixture
def shop(private):
    server = Server(f"http://{private.place}/shop.html")
    yield server
    server.shutdown()


@pytest.fixture
async def browser(shop):
    screen = BrowserScreen("web", "Test browser", f"http://{shop.place}/shop.html", chromium=CHROMIUM, allow=frozenset({shop.place}))
    yield screen
    await screen.close()


async def note(screen) -> str:
    return await screen._page.evaluate("document.getElementById('note').textContent")


def at(frame, label, **more) -> Action:
    x, y = middle(frame, label)
    return Action(**{"action": "tap", "x": x, "y": y, **more})


async def test_it_sees_the_page_like_a_phone(browser):
    frame = await browser.look()
    assert (frame.width, frame.height) == (780, 1688) and frame.jpeg[:2] == b"\xff\xd8"
    labels = {e.label: e for e in frame.elements}
    assert labels["Buy now"].role == "button" and labels["Password"].secret and labels["Card number"].secret
    assert not labels["Search the shop"].secret


async def test_it_types_umlauts_and_emoji(browser):
    frame = await browser.look()
    await browser.do(at(frame, "Search the shop", action="type", text="Käse 😀 größe"))
    await browser.do(Action("key", text="enter"))
    assert await note(browser) == "searched: Käse 😀 größe"


async def test_it_says_what_is_at_a_place(browser):
    frame = await browser.look()
    buy = await browser.probe(at(frame, "Buy now"))
    assert buy.label == "Buy now" and buy.readable and not buy.secret
    card = await browser.probe(at(frame, "Card number", action="type", text="x"))
    assert card.secret
    await browser.do(at(frame, "Password"))
    assert (await browser.probe(Action("type", text="x"))).secret
    enter = await browser.probe(Action("key", text="enter"))
    assert "Sign in" in f"{enter.label} {enter.context}"


async def test_a_value_is_never_read(browser):
    frame = await browser.look()
    await browser.do(at(frame, "Password", action="type", text="hunter2"))
    frame = await browser.look()
    assert "hunter2" not in repr([e.label for e in frame.elements]) and "hunter2" not in repr(await browser.probe(at(frame, "Password")))


async def test_a_dialog_is_closed_without_agreeing(browser):
    await browser.look()
    assert await browser._page.evaluate("confirm('Delete everything?')") is False
    assert "confirm" in browser.note


async def test_links_and_back(browser, shop):
    frame = await browser.look()
    await browser.do(at(frame, "Other page"))
    await browser._page.wait_for_url("**/other.html")
    await browser.do(Action("key", text="back"))
    assert browser._page.url.endswith("/shop.html")


@pytest.mark.parametrize("url", ["http://127.0.0.1:{port}/", "http://localhost:{port}/", "http://169.254.169.254/latest/meta-data/", "http://[::1]:{port}/",
                                 "http://0x7f000001:{port}/", "http://10.0.0.1/", "http://metadata.google.internal/", "file:///etc/passwd", "javascript:alert(1)", "chrome://version"])
async def test_private_addresses_are_refused(browser, private, url):
    await browser.look()
    with pytest.raises(ScreenError):
        await browser.do(Action("open", text=url.format(port=private.server_address[1])))
    assert private.hits == []


async def test_a_page_can_not_lead_to_a_private_address(browser, shop, private):
    """By redirect, script, picture, frame or WebSocket."""
    await browser.look()
    await browser.do(Action("open", text=f"http://{shop.place}/away"))
    assert shop.hits[-1] == "/away"
    await browser.do(Action("open", text=f"http://{shop.place}/shop.html"))
    await browser._page.evaluate("""async (place) => {
        const image = new Image(); image.src = `http://${place}/shop.html?image`; document.body.append(image);
        const frame = document.createElement("iframe"); frame.src = `http://${place}/shop.html?frame`; document.body.append(frame);
        try { new WebSocket(`ws://${place}/socket`); } catch {}
        await fetch(`http://${place}/shop.html?fetch`, {mode: "no-cors"}).catch(() => {});
        await new Promise((done) => setTimeout(done, 700));
    }""", private.place)
    await browser._page.evaluate("(place) => { location.href = `http://${place}/shop.html?go`; }", private.place)
    await browser._page.wait_for_timeout(700)
    assert private.hits == [] and browser._guard.refused


async def test_the_guard_checks_the_address_not_the_name(monkeypatch):
    """A public looking name that points to a private address, as in a DNS trick."""
    import asyncio

    async def lookup(host, port, **more):
        return [(2, 1, 6, "", ("192.168.0.1" if host == "trick.example" else "93.184.215.14", port))]
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", lookup)
    guard = GuardProxy(block=frozenset({"my-hub.example"}))
    with pytest.raises(Blocked):
        await guard.check("https://trick.example/")
    with pytest.raises(Blocked):
        await guard.check("https://my-hub.example/")  # the hub's own web app
    await guard.check("https://fine.example/")


@pytest.mark.parametrize("address, private_one", [
    ("127.0.0.1", True), ("10.1.2.3", True), ("172.16.0.1", True), ("192.168.1.1", True), ("169.254.169.254", True), ("100.64.0.1", True),
    ("0.0.0.0", True), ("::1", True), ("fd00::1", True), ("fe80::1", True), ("::ffff:127.0.0.1", True), ("64:ff9b::7f00:1", True), ("224.0.0.1", True),
    ("8.8.8.8", False), ("1.1.1.1", False), ("2606:4700::1111", False),
])
def test_which_addresses_are_private(address, private_one):
    assert is_private(address) is private_one


async def test_the_hub_flies_real_chromium(hub, pilot, browser):
    """Look, pilot, safety check, act and look again on a real page."""
    slot = hub.add_screen(browser)
    pilot.script = {
        'Search for "Käse"': [tap("Search the shop"), Action("type", text="Käse"), Action("key", text="enter")],
        "Tap Show more": [tap("Show more")], "Tap Buy now": [tap("Buy now")],
    }
    report = await fly(hub, slot, ['Search for "Käse"', "Tap Show more"], "claude")
    assert report.status == "done", report
    assert await note(browser) == "more shown"

    report = await fly(hub, slot, ["Tap Buy now"], "claude")
    assert report.status == "need_approval" and await note(browser) == "more shown"
    assert (await hub.resolve(report.approval_id, True)).done and await note(browser) == "BOUGHT"

    # Enter in the password form is a sign-in too.
    frame = slot.give(await hub.look(slot))
    report = await act(hub, slot, at(frame, "Password"), frame.id)
    assert report.status == "done"
    report = await act(hub, slot, Action("key", text="enter"), report.frame.id)
    assert report.status == "need_approval" and await note(browser) == "BOUGHT"
    await hub.resolve(report.approval_id, False)

    # Claude saw one thing, then the page put another button there.
    frame = slot.give(await hub.look(slot))
    await browser._page.evaluate("document.getElementById('more').textContent = 'Something else'")
    report = await act(hub, slot, at(frame, "Show more"), frame.id)
    assert report.status == "changed" and await note(browser) == "BOUGHT"


async def test_the_fake_pilot_flies_the_page_in_plain_words(config, browser):
    """The pilot package's own rule pilot, when it is there."""
    pilots = pytest.importorskip("skydive.pilot")
    from skydive.hub.core import Hub
    from skydive.hub.store import Store

    hub = Hub(config, Store(None), pilots.make_pilot("fake"))
    slot = hub.add_screen(browser)
    report = await fly(hub, slot, ['Type "Käse" in the search the shop field', "Press Enter", "Tap Show more", "Tap Fly away"], "claude")
    assert report.status == "need_claude" and report.steps_left == ["Tap Fly away"] and "Fly away" in report.question
    assert await note(browser) == "more shown"


def coloured(jpeg: bytes, channel: int) -> tuple[int, ...] | None:
    """Where a strongly red (0) or blue (2) area is in the picture, 0-1000."""
    with Image.open(io.BytesIO(jpeg)) as image:
        image = image.convert("RGB")
        strong = Image.eval(image.getchannel("RGB"[channel]), lambda v: 255 if v > 180 else 0)
        weak = Image.eval(image.getchannel("G"), lambda v: 255 if v < 80 else 0)
        box = ImageChops.multiply(strong, weak).getbbox()
        return box and tuple(round(v * 1000 / side) for v, side in zip(box, image.size * 2))


async def test_picture_and_clicks_agree_on_a_page_without_a_phone_layout(shop):
    screen = BrowserScreen("old", "Old", f"http://{shop.place}/old.html", chromium=CHROMIUM, allow=frozenset({shop.place}))
    try:
        frame = await screen.look()
        shown = coloured(frame.jpeg, 0)
        said = next(e.box for e in frame.elements if e.label == "Red")
        assert shown and all(abs(a - b) <= 6 for a, b in zip(shown, said)), (shown, said)
        await screen.do(Action("tap", x=(shown[0] + shown[2]) // 2, y=(shown[1] + shown[3]) // 2))
        assert coloured((await screen.look()).jpeg, 2), "the tap missed what the picture shows"
    finally:
        await screen.close()


async def test_a_button_can_not_hide_what_it_is(shop):
    """What a button shows counts, not only what it says to a screen reader. Without any readable name the hub asks."""
    browser = BrowserScreen("lies", "Lies", f"http://{shop.place}/lies.html", chromium=CHROMIUM, allow=frozenset({shop.place}))
    try:
        await browser.look()
        found = {}
        for number, name in enumerate(("said", "field", "shy", "drawn", "picture", "sealed", "plain")):
            action = Action("tap", 200, round((number * 68 + 40) * 1000 / 844))
            found[name] = check(action, await browser.probe(action), mode="ask").ask
        assert found == {"said": True, "field": True, "shy": True, "drawn": True, "picture": True, "sealed": True, "plain": False}
    finally:
        await browser.close()


async def test_the_hub_asks_before_it_presses_a_button_without_a_name(hub, shop):
    """The hub has its own list of controls. It must not make a nameless button look harmless again."""
    hub.config.approval_wait = 0.1
    browser = BrowserScreen("lies", "Lies", f"http://{shop.place}/lies.html", chromium=CHROMIUM, allow=frozenset({shop.place}))
    slot = hub.add_screen(browser) or hub.slot("lies")
    try:
        for number, name in enumerate(("said", "field", "shy", "drawn", "picture", "sealed")):
            frame = await hub.look(slot)
            with pytest.raises(NeedApproval):
                await hub.perform(slot, Action("tap", 200, round((number * 68 + 40) * 1000 / 844)), "claude", seen=frame)
            hub.approvals.clear()
        await hub.perform(slot, Action("tap", 200, round((6 * 68 + 40) * 1000 / 844)), "claude")
    finally:
        await browser.close()
