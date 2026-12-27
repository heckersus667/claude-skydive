"""The screen, mouse and keyboard of the computer this runs on: Windows, macOS, or Linux with X11."""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

from ..safety import Target
from ..types import Action, Element, Frame
from . import ScreenError, desktop_labels
from .web import web_url
from .images import make_frame, to_jpeg
from .keys import parse_key

_APP_NAME = re.compile(r"[\w .&+()-]{1,60}")
_MAC = sys.platform == "darwin"


class Stopped(Exception):
    pass


class DesktopScreen:
    kind = "desktop"

    def __init__(self, id: str = "desktop", name: str = "Computer", *, monitor: int = 1):
        self.id, self.name = id, name
        self._monitor = monitor
        # One thread for everything keeps the order and keeps the system libraries happy.
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="desktop")
        self._halt = threading.Event()
        self._area = {"left": 0, "top": 0, "width": 1, "height": 1}
        self._mouse = self._keyboard = None

    async def _run(self, work, *args):
        return await asyncio.get_running_loop().run_in_executor(self._pool, work, *args)

    async def look(self) -> Frame:
        return await self._run(self._look)

    async def probe(self, action: Action) -> Target | None:
        return await self._run(self._probe, action)

    async def do(self, action: Action) -> None:
        self._halt.clear()
        try:
            await self._run(self._do, action)
        except Stopped:
            raise ScreenError("Stopped.") from None

    def halt(self) -> None:
        self._halt.set()

    async def close(self) -> None:
        self.halt()
        self._pool.shutdown(wait=True)
        self._mouse = self._keyboard = None

    # --- everything below runs in the one thread ---

    def _setup(self) -> None:
        if self._mouse:
            return
        if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
            raise ScreenError("No X11 display. On Linux this needs an X11 session, not Wayland.")
        if sys.platform == "win32":
            import contextlib
            import ctypes

            with contextlib.suppress(OSError, AttributeError):
                ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixels on every monitor
        if _MAC:
            from ApplicationServices import AXIsProcessTrusted

            if not AXIsProcessTrusted():
                raise ScreenError(
                    "macOS blocks control. Open System Settings, Privacy & Security, and allow your terminal app "
                    "under Accessibility and under Screen Recording. Then start this program again."
                )
            import Quartz

            if not Quartz.CGPreflightScreenCaptureAccess():  # without it macOS only shows the empty desktop
                Quartz.CGRequestScreenCaptureAccess()
                raise ScreenError("macOS hides the screen. Allow your terminal app under Privacy & Security, Screen Recording, and start this program again.")
        try:
            from pynput import keyboard, mouse
        except ImportError as error:
            raise ScreenError('Install the desktop parts first: pip install "claude-skydive[desktop]"') from error
        self._mouse, self._keyboard = mouse.Controller(), keyboard.Controller()

    def _look(self) -> Frame:
        self._setup()
        import mss

        try:
            with mss.MSS() as grabber:
                monitors = grabber.monitors
                area = monitors[self._monitor if self._monitor < len(monitors) else 1]
                shot = grabber.grab(area)
        except Exception as error:
            raise ScreenError("The computer did not give a picture of its screen.") from error
        self._area = {key: area[key] for key in ("left", "top", "width", "height")}
        image = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        return make_frame(to_jpeg(image, 65, 1600), self._elements())

    def _elements(self) -> tuple[Element, ...]:
        left, top, width, height = (self._area[key] for key in ("left", "top", "width", "height"))
        try:
            found = desktop_labels.controls()
        except Exception:
            return ()  # unreadable: the hub asks the owner more often
        elements = []
        for role, label, (x1, y1, x2, y2), secret in found:
            box = tuple(
                max(0, min(1000, round((value - start) * 1000 / size)))
                for value, start, size in ((x1, left, width), (y1, top, height), (x2, left, width), (y2, top, height))
            )
            if box[2] > box[0] and box[3] > box[1]:
                elements.append(Element(len(elements) + 1, role, label, box, secret))
        return tuple(elements)

    def _probe(self, action: Action) -> Target | None:
        if action.action not in ("tap", "double_tap", "long_press", "right_click", "drag", "type", "key"):
            return None
        x, y = (action.x2, action.y2) if action.action == "drag" else (action.x, action.y)
        try:
            target = desktop_labels.at(*self._point(x, y)) if x is not None else desktop_labels.focused()
        except Exception:
            target = None
        return target or Target(readable=False)

    def _point(self, x: int, y: int) -> tuple[float, float]:
        area = self._area
        return area["left"] + min(area["width"] - 1, x * area["width"] / 1000), area["top"] + min(area["height"] - 1, y * area["height"] / 1000)

    def _pause(self, seconds: float) -> None:
        if self._halt.wait(seconds):
            raise Stopped

    def _do(self, action: Action) -> None:
        self._setup()
        from pynput.mouse import Button

        mouse, kind = self._mouse, action.action
        if action.x is not None and action.y is not None and kind != "drag":
            mouse.position = self._point(action.x, action.y)
            self._pause(0.05)
        match kind:
            case "tap":
                mouse.click(Button.left)
            case "double_tap":
                mouse.click(Button.left, 2)
            case "right_click":
                mouse.click(Button.right)
            case "long_press":
                mouse.press(Button.left)
                try:
                    self._pause((action.ms or 800) / 1000)
                finally:
                    mouse.release(Button.left)
            case "type":
                if action.x is not None:
                    mouse.click(Button.left)
                    self._pause(0.15)
                self._type(action.text or "")
            case "key":
                self._key(action.text or "")
            case "scroll":
                area = self._area  # one notch is about 100 pixels
                notches = [round(amount * size / 100_000) or (amount > 0) - (amount < 0) for amount, size in ((action.dx, area["width"]), (action.dy, area["height"]))]
                mouse.scroll(notches[0], -notches[1])
            case "drag":
                self._drag(action, Button.left)
            case "open":
                self._open(action.text or "")
            case "wait":
                self._pause((action.ms or 1000) / 1000)
            case _:
                raise ScreenError(f"The computer has no action {kind}.")

    def _drag(self, action: Action, button) -> None:
        (x1, y1), (x2, y2) = self._point(action.x, action.y), self._point(action.x2, action.y2)
        self._mouse.position = (x1, y1)
        self._pause(0.05)
        self._mouse.press(button)
        try:
            for step in range(1, 21):
                self._mouse.position = (x1 + (x2 - x1) * step / 20, y1 + (y2 - y1) * step / 20)
                self._pause(0.015)
        finally:
            self._mouse.release(button)

    def _type(self, text: str) -> None:
        if _MAC:
            return self._type_mac(text)
        if sys.platform != "win32":
            from .x11_typing import type_text

            try:
                return type_text(text, self._pause)
            except OSError:
                raise ScreenError("This keyboard has no room for new characters.") from None
        try:
            for character in text:
                self._keyboard.type(character)
                self._pause(0.012)
        except self._keyboard.InvalidCharacterException:
            raise ScreenError("The keyboard could not type one of the characters.") from None

    def _type_mac(self, text: str) -> None:
        # pynput sends only half of an emoji on macOS, so this hands whole pieces of text to the system.
        import Quartz

        for number, line in enumerate(text.replace("\r\n", "\n").split("\n")):
            if number:
                self._key("enter")
            while line:
                piece, line = line[:8], line[8:]
                for down in (True, False):
                    event = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
                    Quartz.CGEventSetFlags(event, 0)
                    Quartz.CGEventKeyboardSetUnicodeString(event, len(piece.encode("utf-16-le")) // 2, piece)
                    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
                self._pause(0.02)

    def _key(self, name: str) -> None:
        from pynput.keyboard import Key, KeyCode

        modifiers, key = parse_key(name)
        main = "cmd" if _MAC else "ctrl"
        if key in ("back", "forward", "reload"):
            modifiers, key = {
                "back": (["cmd"], "[") if _MAC else (["alt"], "left"),
                "forward": (["cmd"], "]") if _MAC else (["alt"], "right"),
                "reload": ([main], "r"),
            }[key]
        special = {"pageup": "page_up", "pagedown": "page_down"}.get(key, key)
        code = getattr(Key, special) if len(special) > 1 else KeyCode.from_char(special)
        held = [getattr(Key, modifier) for modifier in modifiers]
        try:
            for modifier in held:
                self._keyboard.press(modifier)
            self._keyboard.press(code)
            self._keyboard.release(code)
        finally:
            for modifier in reversed(held):
                self._keyboard.release(modifier)

    def _open(self, text: str) -> None:
        text = text.strip()
        if "://" in text or ("." in text and " " not in text and not text.lower().endswith((".exe", ".app"))):
            import webbrowser

            if not webbrowser.open(web_url(text)):
                raise ScreenError("No web browser was found.")
            return
        # App names only. No paths and no arguments, so this can not become a command line.
        if not _APP_NAME.fullmatch(text):
            raise ScreenError("Give the name of an app or a web address.")
        try:
            if sys.platform == "win32":
                os.startfile(text)
            elif _MAC:
                if subprocess.run(["open", "-a", text], capture_output=True, timeout=15).returncode:
                    raise FileNotFoundError
            else:
                subprocess.Popen(["gtk-launch", _linux_app(text)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            raise ScreenError("No app with that name was found.") from None
        time.sleep(0.5)


def _linux_app(name: str) -> str:
    """The id of the desktop entry whose name was asked for."""
    if not shutil.which("gtk-launch"):
        raise ScreenError("Opening apps on Linux needs gtk-launch.")
    folders = [os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share"))] + os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    for folder in folders:
        for entry in sorted(Path(folder, "applications").glob("*.desktop")):
            for line in entry.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("Name=") and line[5:].strip().lower() == name.lower():
                    return entry.stem
    raise FileNotFoundError(name)
