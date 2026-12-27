"""A Chromium window in the cloud, the size of an iPhone."""
from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path

from playwright.async_api import Error as BrowserError
from playwright.async_api import Frame as WebFrame
from playwright.async_api import Page, async_playwright

from ..safety import Target
from ..types import Action, Element, Frame
from . import ScreenError
from .images import make_frame
from .keys import parse_key
from .netguard import Blocked, GuardProxy
from .web import web_url

log = logging.getLogger("skydive")
IPHONE = (390, 844)
_READER = (Path(__file__).parent / "browser_page.js").read_text(encoding="utf-8")
_KEYS = {
    "enter": "Enter", "esc": "Escape", "tab": "Tab", "space": " ", "backspace": "Backspace", "delete": "Delete",
    "up": "ArrowUp", "down": "ArrowDown", "left": "ArrowLeft", "right": "ArrowRight",
    "pageup": "PageUp", "pagedown": "PageDown", "home": "Home", "end": "End",
    "ctrl": "Control", "cmd": "Control", "alt": "Alt", "shift": "Shift",  # Chromium on Linux uses Control
}


class BrowserScreen:
    kind = "browser"

    def __init__(
        self, id: str, name: str, url: str | None = None, *, profile: Path | None = None, chromium: str | None = None,
        size: tuple[int, int] = IPHONE, allow: frozenset[str] = frozenset(), block: frozenset[str] = frozenset(),
    ):
        self.id, self.name, self.url = id, name, url
        self.size = size
        self.note = ""
        self._profile, self._chromium = profile, chromium
        self._guard = GuardProxy(allow, block)
        self._start_lock = asyncio.Lock()
        self._playwright = self._context = None
        self._page: Page | None = None

    # --- life ---

    async def _ready(self) -> Page:
        async with self._start_lock:
            if self._context is None:
                await self._start()
            if self._page is None or self._page.is_closed():
                pages = self._context.pages
                self._page = pages[-1] if pages else await self._context.new_page()
            return self._page

    async def _start(self) -> None:
        await self._guard.start()
        self._playwright = await async_playwright().start()
        options = {
            "executable_path": self._chromium,
            "headless": True,
            "args": ["--force-webrtc-ip-handling-policy=disable_non_proxied_udp", "--disable-dev-shm-usage", "--disable-quic"],
        }
        width, height = self.size
        phone = width < 600
        look = {
            "viewport": {"width": width, "height": height}, "device_scale_factor": 2 if phone else 1,
            # Not is_mobile: it zooms out pages without a viewport tag, and then clicks land beside what the picture shows.
            "has_touch": phone, "accept_downloads": False, "service_workers": "block",
            # <-loopback> sends loopback through the guard too, which refuses it.
            "proxy": {"server": self._guard.url, "bypass": "<-loopback>"},
        }
        try:
            # Chromium's own sandbox keeps a bad page away from the hub. Some hosts do not allow it.
            options["chromium_sandbox"] = True
            try:
                probe = await self._playwright.chromium.launch(**options)
            except BrowserError:
                options["chromium_sandbox"] = False
                probe = await self._playwright.chromium.launch(**options)
                log.warning("This host does not allow Chromium's sandbox, so the cloud browser runs without it.")
            major = probe.version.split(".")[0]
            await probe.close()
            if phone:
                # The normal name of this engine on a phone, so that sites send their phone layout.
                look["user_agent"] = f"Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Mobile Safari/537.36"
            folder = str(self._profile) if self._profile else ""  # "" is a throw-away profile
            self._context = await self._playwright.chromium.launch_persistent_context(folder, **options, **look)
        except BrowserError as error:
            await self.close()
            raise ScreenError("The browser did not start. Is Chromium installed?") from error
        self._context.on("page", self._new_page)
        for page in self._context.pages:
            self._watch(page)
        if self.url:
            page = self._context.pages[0] if self._context.pages else await self._context.new_page()
            with contextlib.suppress(ScreenError):
                await self._open(page, self.url)

    def _new_page(self, page: Page) -> None:
        self._page = page  # a link opened a new tab: follow it
        self._watch(page)

    def _watch(self, page: Page) -> None:
        async def answer(dialog):
            # A page can not be read while its dialog is open, so say no and tell Claude about it.
            self.note = f"The page showed a {dialog.type} box. The hub closed it without agreeing."
            with contextlib.suppress(BrowserError):
                await dialog.dismiss()

        page.on("dialog", answer)

    async def close(self) -> None:
        context, playwright = self._context, self._playwright
        self._context = self._playwright = self._page = None
        with contextlib.suppress(BrowserError):
            if context:
                await context.close()
        if playwright:
            await playwright.stop()
        await self._guard.close()

    # --- look ---

    async def look(self) -> Frame:
        page = await self._ready()
        try:
            jpeg = await page.screenshot(type="jpeg", quality=60, timeout=10_000)
        except BrowserError as error:
            raise ScreenError("The page did not give a picture.") from error
        return make_frame(jpeg, await self._elements(page))

    @staticmethod
    async def _read(frame: WebFrame, method: str, *args):
        return await asyncio.wait_for(frame.evaluate(_READER, [method, *args]), 3)

    async def _origin(self, frame: WebFrame) -> tuple[float, float, float, float] | None:
        """Where a frame sits in the window: x, y, right, bottom."""
        if frame.parent_frame is None:
            return 0, 0, *self.size
        with contextlib.suppress(BrowserError):
            box = await (await frame.frame_element()).bounding_box()
            if box:
                return box["x"], box["y"], box["x"] + box["width"], box["y"] + box["height"]
        return None

    async def _elements(self, page: Page) -> tuple[Element, ...]:
        width, height = self.size
        found: list[Element] = []
        for frame in page.frames[:12]:
            with contextlib.suppress(BrowserError, asyncio.TimeoutError):
                origin = await self._origin(frame)
                if origin is None:
                    continue
                left, top, right, bottom = origin
                for item in await self._read(frame, "list"):
                    x1, y1, x2, y2 = item["box"]
                    x1, x2 = max(left, left + x1), min(right, width, left + x2)
                    y1, y2 = max(top, top + y1), min(bottom, height, top + y2)
                    if x2 - x1 < 4 or y2 - y1 < 4:
                        continue
                    box = (round(x1 * 1000 / width), round(y1 * 1000 / height), round(x2 * 1000 / width), round(y2 * 1000 / height))
                    found.append(Element(len(found) + 1, item["role"], item["label"], box, item["secret"]))
        return tuple(found)

    async def probe(self, action: Action) -> Target | None:
        """What the action would hit. Goes into frames, because card fields live in frames of their own."""
        page = await self._ready()
        if action.action not in ("tap", "double_tap", "long_press", "right_click", "drag", "type", "key"):
            return None
        x, y = (action.x2, action.y2) if action.action == "drag" else (action.x, action.y)
        try:
            if x is not None and y is not None:
                return await self._probe_at(page, *self._pixels(x, y))
            return await self._probe_focus(page, action.action == "key" or "\n" in (action.text or ""))
        except (BrowserError, asyncio.TimeoutError):
            return Target(readable=False)

    async def _probe_at(self, page: Page, px: float, py: float) -> Target:
        frame = page.main_frame
        for _ in range(6):
            left, top, _, _ = await self._origin(frame) or (0, 0, 0, 0)
            found = await self._read(frame, "at", px - left, py - top)
            if not found:
                break
            if not found.get("frame"):
                return Target(**found)
            for child in frame.child_frames:
                box = await self._origin(child)
                if box and box[0] <= px <= box[2] and box[1] <= py <= box[3]:
                    frame = child
                    break
            else:
                break
        return Target(readable=False)

    async def _probe_focus(self, page: Page, enter: bool) -> Target:
        for frame in reversed(page.frames):  # the innermost frame that has the focus
            with contextlib.suppress(BrowserError):
                if not await frame.evaluate("() => document.hasFocus()"):
                    continue
                found = await self._read(frame, "focus", enter)
                if found and not found.get("frame"):
                    return Target(**found)
        return Target()  # nothing has the focus, so keys go to the page itself

    # --- do ---

    def _pixels(self, x: int, y: int) -> tuple[float, float]:
        width, height = self.size
        return min(width - 1, x * width / 1000), min(height - 1, y * height / 1000)

    async def do(self, action: Action) -> None:
        page = await self._ready()
        try:
            await self._do(page, action)
        except BrowserError as error:
            raise ScreenError(f"The browser could not do this: {action.action}.") from error.with_traceback(None)

    async def _do(self, page: Page, action: Action) -> None:
        kind, mouse = action.action, page.mouse
        if action.x is not None and action.y is not None:
            x, y = self._pixels(action.x, action.y)
        else:
            x = y = None
        match kind:
            case "tap":
                await mouse.click(x, y)
            case "double_tap":
                await mouse.dblclick(x, y)
            case "right_click":
                await mouse.click(x, y, button="right")
            case "long_press":
                await mouse.click(x, y, delay=action.ms or 800)
            case "type":
                if x is not None:
                    await mouse.click(x, y)
                put = False
                for frame in page.frames:
                    with contextlib.suppress(BrowserError):
                        put = put or await self._read(frame, "put", action.text)
                if not put:
                    await page.keyboard.insert_text(action.text)  # umlauts and emoji arrive as they are
            case "key":
                await self._key(page, action.text or "")
            case "scroll":
                width, height = self.size
                await mouse.move(*((x, y) if x is not None else (width / 2, height / 2)))
                await mouse.wheel(action.dx * width / 1000, action.dy * height / 1000)
            case "drag":
                await mouse.move(x, y)
                await mouse.down()
                try:
                    await mouse.move(*self._pixels(action.x2, action.y2), steps=12)
                finally:
                    await mouse.up()
            case "open":
                await self._open(page, action.text or "")
            case "wait":
                await asyncio.sleep((action.ms or 1000) / 1000)
            case _:
                raise ScreenError(f"The browser has no action {kind}.")

    async def _key(self, page: Page, name: str) -> None:
        modifiers, key = parse_key(name)
        if key in ("back", "forward", "reload"):
            move = {"back": page.go_back, "forward": page.go_forward, "reload": page.reload}[key]
            with contextlib.suppress(BrowserError):  # a slow page keeps loading
                await move(wait_until="domcontentloaded", timeout=10_000)
            return
        combo = "+".join([_KEYS[m] for m in modifiers] + [_KEYS.get(key, key.upper() if key.startswith("f") and len(key) > 1 else key)])
        await page.keyboard.press(combo)

    async def _open(self, page: Page, text: str) -> None:
        url = web_url(text)
        if url != "about:blank":
            try:
                await self._guard.check(url)
            except Blocked:
                raise ScreenError("Skydive does not open private or local addresses.") from None
            except (OSError, ValueError):
                raise ScreenError("There is no such web address.") from None
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=15_000)
        except BrowserError as error:
            if "Timeout" not in str(error):  # a slow page keeps loading
                raise ScreenError("The page could not be opened.") from None
