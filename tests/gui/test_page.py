"""The page in a phone sized browser: login, live picture, touch, stop, approvals, screens, settings."""
from __future__ import annotations

import time
from pathlib import Path

import pytest

GUI = Path(__file__).resolve().parents[2] / "skydive" / "gui"


def wait_until(check, seconds=5):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return
        time.sleep(0.03)
    raise AssertionError("it did not happen in time")


def bodies(hub, path):
    return [body for _, where, body in hub.demo.calls if where == path]


def actions(hub):
    return [body["action"] for body in bodies(hub, "/api/act")]


def tab(page, name):
    page.click(f".tabs [data-tab={name}]")


def at(page, x, y):
    box = page.locator(".picture").bounding_box()
    return box["x"] + box["width"] * x / 1000, box["y"] + box["height"] * y / 1000


def fingers(page, kind, *points):
    page.evaluate("""([kind, points]) => {
      const box = document.querySelector('.stage-box');
      for (const [id, x, y] of points) box.dispatchEvent(new PointerEvent(kind, { pointerId: id, pointerType: 'touch', clientX: x, clientY: y, bubbles: true, cancelable: true }));
    }""", [kind, [list(p) for p in points]])


# ---- login ----
def test_login(phone, hub, shot):
    page = phone(login=False)
    page.wait_for_selector("#password")
    shot(page, "login-light")
    page.fill("#password", "wrong")
    page.click("#login button")
    page.wait_for_selector("text=That password is not right.")
    page.fill("#password", hub.password)
    page.keyboard.press("Enter")
    page.wait_for_selector(".stage-box:not(.empty)")
    cookie = next(c for c in page.context.cookies() if c["name"] == "sd_session")
    assert cookie["httpOnly"] and cookie["sameSite"] == "Strict"
    assert page.evaluate("document.cookie") == ""


def test_expired_login_goes_back_to_the_password(phone, hub):
    page = phone()
    hub.sessions.clear()
    hub.drop_pages()
    page.wait_for_selector("#password")
    assert page.evaluate("localStorage.getItem('skydive.events')") is None


def test_logout(phone, hub):
    page = phone()
    tab(page, "settings")
    page.click("text=Log out")
    page.wait_for_selector("#password")
    assert not hub.sessions


# ---- touch ----
def test_tap_hits_the_same_place_on_the_screen(phone, hub, shot):
    page = phone()
    shot(page, "fly-light")
    page.touchscreen.tap(*at(page, 500, 520))
    wait_until(lambda: hub.demo.screens["browser"]["scene"] == "browser-shop")
    action = actions(hub)[0]
    assert action["action"] == "tap" and abs(action["x"] - 500) <= 3 and abs(action["y"] - 520) <= 3
    page.wait_for_selector(".recent >> text=Tap \"Trail Shop\"")


def test_two_quick_taps_are_one_double_tap(phone, hub):
    page = phone()
    for _ in range(2):
        page.touchscreen.tap(*at(page, 100, 900))
    wait_until(lambda: actions(hub))
    page.wait_for_timeout(500)
    assert [a["action"] for a in actions(hub)] == ["double_tap"]


@pytest.mark.parametrize("name, expected", [("Cloud browser", "right_click"), ("My iPhone", "long_press")])
def test_hold(phone, hub, name, expected):
    hub.demo.add_screen("iphone", "My iPhone", "phone")
    page = phone()
    tab(page, "screens")
    page.click(f"article:has(h3:text-is('{name}')) >> text=Open")
    page.wait_for_selector(".stage-box:not(.empty)")
    x, y = at(page, 300, 400)
    fingers(page, "pointerdown", (1, x, y))
    page.wait_for_timeout(600)
    fingers(page, "pointerup", (1, x, y))
    wait_until(lambda: actions(hub))
    assert actions(hub)[0]["action"] == expected


def test_a_very_long_scroll_is_cut_to_what_the_hub_takes(phone, hub):
    page = phone()
    page.locator(".stage-box").dispatch_event("wheel", {"deltaY": 90000, "deltaX": 0, "clientX": 200, "clientY": 200})
    wait_until(lambda: actions(hub))
    assert actions(hub)[0]["dy"] == 3000


def test_swipe_up_scrolls_down(phone, hub):
    page = phone()
    x, y = at(page, 500, 700)
    fingers(page, "pointerdown", (1, x, y))
    for step in range(1, 8):
        fingers(page, "pointermove", (1, x, y - step * 12))
        page.wait_for_timeout(30)
    fingers(page, "pointerup", (1, x, y - 84))
    page.wait_for_timeout(500)
    assert {a["action"] for a in actions(hub)} == {"scroll"}
    height = page.locator(".picture").bounding_box()["height"]
    assert sum(a["dy"] for a in actions(hub)) == pytest.approx(84 / height * 1000, abs=40)


def test_hold_and_move_drags(phone, hub):
    page = phone()
    x, y = at(page, 200, 300)
    fingers(page, "pointerdown", (1, x, y))
    page.wait_for_timeout(600)
    fingers(page, "pointermove", (1, *at(page, 600, 500)))
    fingers(page, "pointerup", (1, *at(page, 600, 500)))
    wait_until(lambda: actions(hub))
    drag = actions(hub)[0]
    assert drag["action"] == "drag"
    assert [drag[k] for k in ("x", "y", "x2", "y2")] == pytest.approx([200, 300, 600, 500], abs=4)


def test_pinch_zooms_only_on_the_phone_and_taps_still_fit(phone, hub, shot):
    page = phone()
    before = page.locator(".picture").bounding_box()
    cx, cy = at(page, 500, 500)
    fingers(page, "pointerdown", (1, cx - 30, cy), (2, cx + 30, cy))
    fingers(page, "pointermove", (1, cx - 75, cy), (2, cx + 75, cy))
    fingers(page, "pointerup", (1, cx - 75, cy), (2, cx + 75, cy))
    after = page.locator(".picture").bounding_box()
    assert after["width"] > before["width"] * 2
    assert actions(hub) == []
    page.touchscreen.tap(*at(page, 500, 520))
    wait_until(lambda: hub.demo.screens["browser"]["scene"] == "browser-shop")
    shot(page, "fly-zoomed")
    page.click(".unzoom")
    assert page.locator(".picture").bounding_box()["width"] == pytest.approx(before["width"], abs=1)


# ---- text box ----
def test_pilot_gets_short_steps(phone, hub):
    page = phone()
    page.fill("#say", "open the weather then go back")
    page.keyboard.press("Enter")
    wait_until(lambda: bodies(hub, "/api/fly"))
    assert bodies(hub, "/api/fly")[0]["steps"] == ["open the weather", "go back"]


def test_pilot_asks_when_it_is_not_sure(phone, hub):
    page = phone()
    page.fill("#say", "feed the cat")
    page.click(".go")
    page.wait_for_selector("#toast:has-text('The pilot is not sure')")
    assert page.input_value("#say") == "feed the cat"   # can be changed and sent again


def test_waiting_for_the_owner_gives_the_rest_back(phone, hub):
    page = phone()
    page.route("**/api/fly", lambda route: route.fulfill(json={
        "status": "need_approval", "approval_id": "a", "steps_left": ["buy it", "go back"], "did": []}))
    page.fill("#say", "open the shop; buy it; go back")
    page.click(".go")
    wait_until(lambda: page.input_value("#say") == "buy it; go back")


def test_after_a_no_the_page_says_so(phone, hub):
    page = phone()
    page.fill("#say", "open the shop; buy it")
    page.click(".go")
    page.click(".approval button:has-text('Deny')")
    page.wait_for_selector("#toast:has-text('You said no')")
    assert page.input_value("#say") == ""   # the refused step is not offered again


def test_typed_text_in_a_question_is_only_a_length(phone, hub):
    page = phone()
    approval = {"id": "t1", "screen": "browser", "ts": time.time(), "text": "Type 12 characters into Password.",
                "action": {"action": "type", "text": "(12 characters)"}}
    hub.demo.approvals["t1"] = approval
    hub.demo.push_state()
    page.wait_for_selector(".approval dd:text-is('Type 12 characters')")


def test_typing_sends_exact_text_and_keys(phone, hub, shot):
    page = phone()
    page.click("[role=radio]:has-text('Type')")
    shot(page, "fly-type")
    page.fill("#say", "  Secret then more ")
    page.click(".go")
    page.click("[aria-label='Delete backwards']")
    wait_until(lambda: len(actions(hub)) == 2)
    assert actions(hub) == [{"action": "type", "text": "  Secret then more "}, {"action": "key", "text": "Backspace"}]
    page.wait_for_selector(".recent >> text=Press Backspace")
    assert "Secret" not in page.inner_text("#app")


NO_SPEECH = """delete window.SpeechRecognition;
Object.defineProperty(window, 'webkitSpeechRecognition', { value: undefined });"""

FAKE_SPEECH = """delete window.SpeechRecognition;
window.webkitSpeechRecognition = class {
  start() { setTimeout(() => { const word = [{ transcript: 'open the shop' }]; word.isFinal = true;
    this.onresult({ results: [word] }); this.onend(); }, 50); }
  stop() { this.onend(); }
};"""

REFUSED_SPEECH = """delete window.SpeechRecognition;
window.webkitSpeechRecognition = class {
  start() { setTimeout(() => { this.onerror({ error: 'service-not-allowed' }); this.onend(); }, 20); }
  stop() {}
};"""


@pytest.mark.parametrize("setup", [NO_SPEECH, REFUSED_SPEECH])
def test_microphone_falls_back_to_the_keyboard(phone, setup):
    page = phone(setup=setup)
    page.click(".say [aria-label=Speak]")
    page.wait_for_selector("#toast:has-text('microphone key on the iPhone keyboard')")
    assert page.evaluate("document.activeElement.id") == "say"


def test_microphone_fills_the_box_but_sends_nothing(phone, hub):
    page = phone(setup=FAKE_SPEECH)
    page.click(".say [aria-label=Speak]")
    wait_until(lambda: page.input_value("#say") == "open the shop")
    assert bodies(hub, "/api/fly") == []


# ---- stop ----
@pytest.mark.parametrize("name", ["fly", "screens", "activity", "settings"])
def test_stop_is_on_every_tab(phone, hub, name):
    page = phone()
    tab(page, name)
    page.click(".stop")
    wait_until(lambda: hub.demo.stopped)
    page.wait_for_selector(".banner.stopped")
    # A second hurried tap on the same place must not start things again.
    page.locator(".stop").click(force=True)
    page.wait_for_timeout(200)
    assert hub.demo.stopped and bodies(hub, "/api/resume") == []


def test_stop_works_over_an_open_question(phone, hub):
    page = phone()
    page.fill("#say", "open the shop then buy it")
    page.click(".go")
    page.wait_for_selector(".approval")
    page.click(".stop")
    page.wait_for_selector(".approval", state="detached")
    assert hub.demo.stopped and not hub.demo.approvals
    assert hub.demo.screens["browser"]["scene"] == "browser-shop"


def test_stopped_blocks_touch_until_resume(phone, hub, shot):
    page = phone()
    page.click(".stop")
    page.wait_for_selector(".banner.stopped")
    shot(page, "fly-stopped")
    page.touchscreen.tap(*at(page, 500, 520))
    page.wait_for_selector("#toast:has-text('Tap Resume first')")
    assert actions(hub) == []
    page.click(".banner >> text=Resume")
    wait_until(lambda: not hub.demo.stopped)


def test_stop_keeps_trying_when_the_hub_does_not_answer(phone, hub):
    page = phone()
    page.route("**/api/stop", lambda route: route.abort())
    page.click(".stop")
    page.wait_for_selector("#toast:has-text('NOT done yet')")
    assert not hub.demo.stopped
    page.unroute("**/api/stop")
    page.wait_for_selector(".banner.stopped")
    assert hub.demo.stopped


# ---- approvals ----
@pytest.mark.parametrize("allow", [True, False])
def test_question_shows_the_exact_action(phone, hub, shot, allow):
    page = phone()
    tab(page, "settings")   # it must appear over every tab
    page.evaluate("""() => { fetch('/api/fly', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ screen: 'browser', steps: ['open the shop', 'buy it'] }) }); }""")
    page.wait_for_selector(".approval >> text=This looks like buying or paying.")
    page.wait_for_selector(".approval >> text=Tap on the marked place")
    page.wait_for_selector(".approval canvas:visible")
    if allow:
        shot(page, "approval-light")
    page.click(f".approval button:has-text('{'Allow' if allow else 'Deny'}')")
    page.wait_for_selector(".approval", state="detached")
    wait_until(lambda: not hub.demo.screens["browser"]["busy"])
    assert hub.demo.screens["browser"]["scene"] == ("browser-thanks" if allow else "browser-shop")


def test_allow_can_not_be_hit_by_a_tap_that_was_already_on_its_way(phone, hub):
    page = phone()
    page.fill("#say", "open the shop then buy it")
    page.click(".go")
    page.wait_for_selector(".approval")
    assert page.locator(".approval .primary").is_disabled()
    page.wait_for_selector(".approval .primary:enabled")


def test_question_text_from_a_page_stays_text(phone, hub):
    page = phone()
    buy = next(s for s in hub.demo.scenes["browser-shop"]["spots"] if s.get("ask"))
    buy["ask"] = "<img src=x onerror=\"document.title='bad'\"><b>Buy</b>"
    page.fill("#say", "open the shop then buy it")
    page.click(".go")
    page.wait_for_selector(".approval-text")
    assert "<b>Buy</b>" in page.inner_text(".approval-text")
    assert page.locator(".approval img, .approval b").count() == 0 and page.title() == "Claude Skydive"


def test_look_first_then_answer(phone, hub, shot):
    page = phone()
    page.fill("#say", "open the shop then buy it")
    page.click(".go")
    page.click("text=Look first")
    page.wait_for_selector(".waiting >> text=Waiting for your OK: 1")
    shot(page, "approval-waiting")
    page.click(".waiting")
    page.wait_for_selector(".approval")


# ---- screens ----
def test_add_and_remove_a_browser(phone, hub, shot):
    page = phone()
    tab(page, "screens")
    shot(page, "screens-light")
    page.click(".group .row:has-text('Cloud browser')")
    page.fill("#name", "Travel")
    page.fill("#url", "example.com")
    shot(page, "screens-add-browser")
    page.click("text=Add browser")
    page.wait_for_selector(".picker:has-text('Travel')")
    assert bodies(hub, "/api/screens")[0] == {"kind": "browser", "name": "Travel", "url": "https://example.com"}
    tab(page, "screens")
    page.click("[aria-label='More for Travel']")
    shot(page, "screens-menu")
    page.click(".sheet >> text=Remove")
    page.wait_for_selector("text=Remove Travel?")
    page.click(".answers >> text=Remove")
    page.wait_for_selector("article:has-text('Travel')", state="detached")


@pytest.mark.parametrize("kind, name", [("PC or Mac", "desktop"), ("iPhone", "iphone")])
def test_pair_shows_code_and_command(phone, hub, shot, kind, name):
    page = phone(permissions=["clipboard-read", "clipboard-write"])
    hub.demo.pair_seconds = 2.5
    tab(page, "screens")
    page.click(f".group .row:has(.row-title:text-is('{kind}'))")
    page.fill("#name", "My device")
    page.click("text=Get a code")
    page.wait_for_selector(".code")
    shot(page, f"pair-{name}")
    page.click(".copy button")
    page.wait_for_selector("text=Copied")
    command = page.inner_text(".copy-value")
    assert page.evaluate("navigator.clipboard.readText()") == command and f"--screen {name}" in command
    page.wait_for_selector(".picker:has-text('My device')")   # it goes there by itself
    page.wait_for_selector(".stage-box:not(.empty)")
    shot(page, f"fly-{name}")


def test_stop_only_one_screen(phone, hub):
    page = phone()
    tab(page, "screens")
    page.click("[aria-label='More for Office PC']")
    page.click("text=Stop this screen")
    wait_until(lambda: hub.demo.screens["desktop"]["stopped"])
    assert not hub.demo.stopped
    page.wait_for_selector("article:has-text('Office PC') >> text=Stopped")


def test_one_stopped_screen_can_go_on_from_the_fly_tab(phone, hub):
    page = phone()
    hub.demo.stop("browser")
    page.wait_for_selector(".banner >> text=This screen is stopped.")
    page.touchscreen.tap(*at(page, 500, 520))
    page.wait_for_selector("#toast:has-text('Tap Resume first')")
    page.click(".banner >> text=Resume")
    wait_until(lambda: not hub.demo.screens["browser"]["stopped"])
    assert bodies(hub, "/api/resume") == [{"screen": "browser"}]


def test_no_screens(phone, hub, shot):
    page = phone()
    for screen in list(hub.demo.screens):
        hub.demo.remove_screen(screen)
    page.wait_for_selector("text=No screen yet")
    shot(page, "fly-empty")
    page.click("text=Add a screen")
    page.wait_for_selector("h1:has-text('Screens')")


# ---- activity and settings ----
def test_activity_shows_who_did_what(phone, hub, shot):
    page = phone()
    hub.demo.event("browser", "claude", "Looked at the screen")
    hub.demo.event("browser", "pilot", "Tapped Weather")
    hub.demo.event("browser", "you", "Typed 9 characters")
    tab(page, "activity")
    page.wait_for_selector(".event:has-text('Typed 9 characters')")
    shot(page, "activity-light")
    page.click("[role=radio]:has-text('Claude')")
    page.wait_for_selector(".event:has-text('Tapped Weather')", state="detached")
    assert page.locator(".event").count() == 1


def test_settings(phone, hub, shot):
    page = phone()
    tab(page, "settings")
    shot(page, "settings-light")
    page.click("[role=radio]:has-text('Auto')")
    wait_until(lambda: hub.demo.mode == "auto")
    page.wait_for_selector("text=secret fields still ask you")
    page.click(".row:has(.row-title:text-is('Claude'))")
    page.wait_for_selector(f".copy-value:has-text('{hub.url}/mcp')")
    page.wait_for_selector("text=does not start with https")
    shot(page, "connect-claude")


def test_take_access_away_from_claude(phone, hub):
    hub.demo.claude = {"connected": True, "last_seen": time.time()}
    page = phone()
    tab(page, "settings")
    page.click(".row:has(.row-title:text-is('Claude'))")
    page.click("text=Take Claude's access away")
    page.wait_for_selector(".row:has-text('Last seen at')")
    assert not hub.demo.claude["connected"]


def test_german_and_the_switch(phone, shot):
    page = phone(language="de-DE")
    assert page.evaluate("document.documentElement.lang") == "de"
    shot(page, "fly-german")
    tab(page, "settings")
    page.wait_for_selector("text=Wann du gefragt wirst")
    shot(page, "settings-german")
    page.select_option("#language", "en")
    page.wait_for_selector("text=When to ask you")
    page.reload()
    page.wait_for_selector("text=When to ask you")


# ---- connection ----
def test_reconnects_and_marks_old_pictures(phone, hub):
    page = phone()
    page.route("**/api/state", lambda route: route.abort())
    page.evaluate("""() => { window.RealSocket = window.WebSocket;
      window.WebSocket = class { constructor() { setTimeout(() => this.onclose?.(), 5); } close() {} }; }""")
    hub.drop_pages()
    page.wait_for_selector(".banner.down")
    page.wait_for_selector(".badge:has-text('Old picture')")
    page.touchscreen.tap(*at(page, 500, 520))
    page.wait_for_selector("#toast:has-text('Nothing was sent')")
    assert actions(hub) == []
    page.evaluate("() => { window.WebSocket = window.RealSocket; }")
    page.unroute("**/api/state")
    page.evaluate("() => { dispatchEvent(new Event('online')); }")
    page.wait_for_selector(".badge:has-text('Live')")
    page.wait_for_selector(".banner.down", state="detached")


def test_comes_back_after_the_background(phone, hub):
    page = phone()
    first = hub.open_pages()
    page.evaluate("""() => { let hidden = true;
      Object.defineProperty(document, 'hidden', { get: () => hidden, configurable: true });
      document.dispatchEvent(new Event('visibilitychange'));
      return new Promise((done) => setTimeout(() => { hidden = false; document.dispatchEvent(new Event('visibilitychange')); done(); }, 2700)); }""")
    wait_until(lambda: hub.open_pages() and hub.open_pages() != first)
    page.wait_for_selector(".badge:has-text('Live')")


def test_saved_app_opens_without_the_hub_and_holds_no_data(phone, hub):
    page = phone()
    page.evaluate("() => navigator.serviceWorker.ready.then(() => null)")
    page.wait_for_timeout(300)
    names = page.evaluate("""async () => { const found = []; for (const name of await caches.keys())
      for (const request of await (await caches.open(name)).keys()) found.push(new URL(request.url).pathname); return found; }""")
    assert "/" in names and "/js/main.js" in names
    assert not [n for n in names if n.startswith(("/api", "/ws"))]
    page.context.set_offline(True)
    page.reload()
    page.wait_for_selector(".banner.down")


def test_service_worker_lists_every_file():
    listed = (GUI / "sw.js").read_text("utf-8")
    for file in [*GUI.glob("js/**/*.js"), *GUI.glob("css/*.css")]:
        assert f'"/{file.relative_to(GUI).as_posix()}"' in listed


def test_both_languages_have_the_same_texts(phone):
    page = phone(login=False)
    missing = page.evaluate("""async () => {
      const [en, de] = await Promise.all(['en', 'de'].map((l) => import(`/js/lang/${l}.js`).then((m) => m.default)));
      const holes = (text) => (text.match(/\\{\\w+\\}/g) ?? []).sort().join();
      return [...new Set([...Object.keys(en), ...Object.keys(de)])].filter((k) => !en[k] || !de[k] || holes(en[k]) !== holes(de[k])); }""")
    assert missing == []
