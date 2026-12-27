"""Does it fit and can it be used: small and large iPhones, light and dark, English and German, big text."""
from __future__ import annotations

import io

import pytest
from PIL import Image

from test_page import tab

SIZES = {"320x568": (320, 568), "375x667": (375, 667), "430x932": (430, 932), "844x390": (844, 390)}

# Finds everything that is cut off, too small for a finger, or without a name for VoiceOver.
CHECK = """() => {
  const problems = [];
  const seen = (n) => n.checkVisibility({ visibilityProperty: true }) && !n.closest('[inert]') && n.getBoundingClientRect().width > 0;
  const say = (what, n) => problems.push(`${what}: <${n.tagName.toLowerCase()} class="${n.className?.baseVal ?? n.className}"> ${(n.getAttribute('aria-label') ?? n.textContent).slice(0, 40)}`);
  if (document.documentElement.scrollWidth > innerWidth) problems.push('the page can be moved sideways');
  for (const n of document.querySelectorAll('button, a, input, textarea, select')) {
    if (!seen(n)) continue;
    const r = n.getBoundingClientRect();
    if (r.width < 43.5 || r.height < 43.5) say(`small target ${Math.round(r.width)}x${Math.round(r.height)}`, n);
    if ((r.left < -1 || r.right > innerWidth + 1) && !n.closest('.keys')) say('outside', n);
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(n.tagName)) {
      if (parseFloat(getComputedStyle(n).fontSize) < 16) say('Safari would zoom in', n);
      if (!n.labels?.length && !n.getAttribute('aria-label')) say('no label', n);
    } else if (!(n.getAttribute('aria-label') ?? n.textContent).trim()) say('no name', n);
  }
  for (const n of document.querySelectorAll('h1, h2, h3, p, small, span, dd, dt, time, li, label')) {
    if (seen(n) && !n.closest('.picker') && n.scrollWidth > n.clientWidth + 1 && getComputedStyle(n).display !== 'inline') say('text is cut', n);
  }
  return problems;
}"""

# WCAG contrast of every visible text. See-through surfaces are mixed with what is behind them, down to the first solid colour.
CONTRAST = """() => {
  const pen = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true });
  const rgba = (color) => { pen.clearRect(0, 0, 1, 1); pen.fillStyle = color; pen.fillRect(0, 0, 1, 1); return [...pen.getImageData(0, 0, 1, 1).data]; };
  const light = ([r, g, b]) => [r, g, b].map((v) => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4).reduce((sum, v, i) => sum + v * [.2126, .7152, .0722][i], 0);
  const problems = new Set();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const n = walker.currentNode.parentElement;
    if (!walker.currentNode.data.trim() || !n.checkVisibility({ opacityProperty: true }) || n.closest('[inert], :disabled, script, noscript, .toast, option')) continue;
    const layers = [];
    for (let back = n; back; back = back.parentElement) {
      const color = rgba(getComputedStyle(back).backgroundColor);
      layers.push(color);
      if (color[3] === 255) break;
    }
    const behind = layers.reverse().reduce((under, [r, g, b, a]) => [r, g, b].map((v, i) => v * a / 255 + (under[i] ?? 255) * (1 - a / 255)), []);
    const style = getComputedStyle(n);
    const [a, b] = [light(rgba(style.color)), light(behind)].sort((x, y) => y - x);
    const ratio = (a + .05) / (b + .05);
    const big = parseFloat(style.fontSize) >= 24 || (parseFloat(style.fontSize) >= 18.6 && style.fontWeight >= 700);
    if (ratio < (big ? 3 : 4.5)) problems.add(`${ratio.toFixed(2)} ${walker.currentNode.data.trim().slice(0, 30)}`);
  }
  return [...problems];
}"""


def test_the_checks_really_find_problems(phone):
    page = phone()
    page.evaluate("""() => {
      const main = document.querySelector('#tab-fly');
      const bad = Object.assign(document.createElement('button'), { className: 'bad' });
      bad.style.cssText = 'position:absolute;left:380px;top:0;width:20px;height:20px';
      const pale = Object.assign(document.createElement('p'), { textContent: 'pale words' });
      pale.style.cssText = 'position:absolute;top:0;color:#bbb;background:#fff';
      main.append(bad, pale); }""")
    text = " ".join(page.evaluate(CHECK))
    assert "small target 20x20" in text and "outside" in text and "no name" in text
    assert "pale words" in " ".join(page.evaluate(CONTRAST))


def visit(page, look):
    """Calls look(name) on every tab and in every sheet."""
    for name in ("fly", "screens", "activity", "settings"):
        tab(page, name)
        look(name)
    tab(page, "fly")
    page.click("[role=radio] >> nth=1")
    look("fly-type")
    tab(page, "screens")
    for number, name in enumerate(("add-browser", "add-iphone", "add-desktop")):
        page.click(f".tab-screens .group .row >> nth={number}")
        look(name)
        if number:
            page.click(".sheet form .btn")
            page.wait_for_selector(".code")
            look(f"{name}-code")
        page.click(".sheet-head .round")
        page.wait_for_selector(".sheet", state="detached")
    tab(page, "settings")
    for number, name in enumerate(("connect", "install", "ashell")):
        page.click(f".tab-settings button.row:not(.danger) >> nth={number}")
        page.wait_for_selector(".sheet .steps")
        page.wait_for_timeout(120)
        look(name)
        page.click(".sheet-head .round")
        page.wait_for_selector(".sheet", state="detached")
    tab(page, "fly")
    page.click("[role=radio] >> nth=0")
    page.fill("#say", "shop; buy")
    page.click(".go")
    page.wait_for_selector(".approval .primary:enabled")
    page.wait_for_timeout(400)
    for answer in page.locator(".approval .answers .btn").all():   # both answers can be seen without scrolling
        box = answer.bounding_box()
        assert box["y"] + box["height"] <= page.viewport_size["height"]
    look("approval")


@pytest.mark.parametrize("language", ["en-US", "de-DE"])
@pytest.mark.parametrize("size", SIZES)
def test_fits(phone, hub, shot, size, language):
    hub.demo.pair_seconds = 60
    width, height = SIZES[size]
    page = phone(size={"width": width, "height": height}, language=language)
    hub.demo.event("browser", "claude", "Looked at the screen and read a rather long title that needs two lines")
    found = {}

    def look(name):
        if problems := page.evaluate(CHECK):
            found[name] = problems
        if name in ("fly", "screens", "settings", "approval", "add-iphone-code"):
            shot(page, f"{size}-{language[:2]}-{name}")

    visit(page, look)
    assert found == {}


@pytest.mark.parametrize(("width", "height", "letters"), [(375, 812, 24), (320, 568, 21)])
def test_big_text_from_the_iphone_settings(phone, hub, shot, width, height, letters):
    """The iPhone can make text much larger. Nothing may be cut off then."""
    hub.demo.pair_seconds = 60
    page = phone(size={"width": width, "height": height}, language="de-DE")
    page.evaluate("(size) => document.styleSheets[0].insertRule(`html { font-size: ${size}px !important; }`, 0)", letters)
    found = {}

    def look(name):
        if problems := page.evaluate(CHECK):
            found[name] = problems
        if name in ("fly", "settings", "approval"):
            shot(page, f"bigtext-{width}-{name}")

    visit(page, look)
    assert found == {}


@pytest.mark.parametrize("dark", [False, True])
def test_contrast(phone, hub, shot, dark):
    hub.demo.pair_seconds = 60
    page = phone(dark=dark)
    for who in ("claude", "pilot", "you", "hub"):
        hub.demo.event("browser", who, f"Something by {who}")
    found = {}

    def look(name):
        page.wait_for_timeout(320)
        if problems := page.evaluate(CONTRAST):
            found[name] = problems
        if dark:
            shot(page, f"dark-{name}")

    visit(page, look)
    page.click(".stop")
    page.wait_for_selector(".banner.stopped")
    look("stopped")
    assert found == {}


@pytest.mark.parametrize("dark", [False, True])
def test_text_can_be_read_everywhere_on_the_sky(phone, dark):
    """The sky has many colours. This looks at the real pixels, not at the style sheet."""
    page = phone(dark=dark)
    page.evaluate("() => { document.getElementById('app').style.visibility = 'hidden'; }")
    picture = Image.open(io.BytesIO(page.screenshot())).convert("RGB").resize((39, 84))
    inks = page.evaluate("""() => ['--ink', '--ink-2', '--accent'].map((name) => {
      const pen = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d');
      pen.fillStyle = getComputedStyle(document.documentElement).getPropertyValue(name);
      pen.fillRect(0, 0, 1, 1);
      return [...pen.getImageData(0, 0, 1, 1).data].slice(0, 3); })""")

    def light(color):
        parts = [v / 255 / 12.92 if v / 255 <= 0.04045 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in color]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
    sky = [light(picture.getpixel((x, y))) for x in range(39) for y in range(84)]
    assert max(sky) - min(sky) > 0.005, "the sky is not painted"
    for ink in map(light, inks):
        assert min((max(ink, s) + 0.05) / (min(ink, s) + 0.05) for s in sky) >= 4.5


def test_the_last_row_can_be_scrolled_out_from_under_the_bar(phone):
    """The pages reach under the floating bars. The first and the last thing must still come free."""
    page = phone(size={"width": 375, "height": 667})
    for name in ("screens", "settings"):
        tab(page, name)
        box = page.locator(f"#tab-{name} .scroll")
        assert box.locator("> *").first.bounding_box()["y"] >= page.locator(".banner").bounding_box()["y"] + page.locator(".banner").bounding_box()["height"]
        box.evaluate("(node) => { node.scrollTop = node.scrollHeight; }")
        last = box.locator("> *").last.bounding_box()
        assert last["y"] + last["height"] <= page.locator(".tabs").bounding_box()["y"]


def test_keyboard_keeps_stop_and_text_box_in_view(phone):
    """iOS lays the keyboard over the page and only the visual viewport gets smaller."""
    page = phone(setup="""
      const fake = Object.assign(new EventTarget(), { height: 844, offsetTop: 0, scale: 1 });
      Object.defineProperty(window, 'visualViewport', { value: fake });""")
    page.focus("#say")
    page.evaluate("() => { Object.assign(visualViewport, { height: 844 - 336, offsetTop: 90 }); visualViewport.dispatchEvent(new Event('resize')); }")
    top, bottom = 90, 90 + 844 - 336
    for selector in (".stop", "#say", ".go"):
        box = page.locator(selector).bounding_box()
        assert box["y"] >= top and box["y"] + box["height"] <= bottom, selector
    assert page.locator(".picture").bounding_box()["height"] > 90
    assert not page.locator(".tabs").is_visible()


def test_safe_areas(phone, hub, shot):
    page = phone()
    page.context.new_cdp_session(page).send("Emulation.setSafeAreaInsetsOverride", {
        "insets": {"top": 59, "topMax": 59, "bottom": 34, "bottomMax": 34, "left": 0, "leftMax": 0, "right": 0, "rightMax": 0}})
    page.wait_for_timeout(200)
    assert page.locator(".stop").bounding_box()["y"] >= 59
    label = page.locator(".tabs span").first.bounding_box()
    assert label["y"] + label["height"] <= 844 - 34
    shot(page, "safe-areas")


def test_reduced_motion(phone):
    page = phone(reduced_motion="reduce")
    tab(page, "settings")
    page.click(".tab-settings button.row >> nth=1")
    assert page.evaluate("() => parseFloat(getComputedStyle(document.querySelector('.sheet')).animationDuration)") < 0.001


def test_keys_of_a_real_keyboard_and_focus(phone):
    """Focus goes into a sheet, stays there, and comes back. Stop is always reachable."""
    page = phone(touch=False)
    tab(page, "settings")
    row = page.locator(".tab-settings button.row >> nth=1")
    row.focus()
    page.keyboard.press("Enter")
    page.wait_for_selector(".sheet")
    reached = set()
    for _ in range(8):
        page.keyboard.press("Tab")
        reached.add(page.evaluate("() => document.activeElement.className"))
    assert "stop" in reached and not any("row" in name for name in reached)
    page.locator(".sheet .round").focus()
    page.keyboard.press("Escape")
    page.wait_for_selector(".sheet", state="detached")
    assert row.evaluate("(node) => node === document.activeElement")
