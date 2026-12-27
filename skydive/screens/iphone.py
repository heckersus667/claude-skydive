"""A real iPhone, through the separate program agent-iphone.

agent-iphone (github.com/minpeter/agent-iphone, AGPL-3.0) is installed by the owner on a Linux, macOS or
Windows computer and only started from here as its own program. None of its code is part of Skydive.
It needs iOS 27 or later, Developer Mode, and one pairing over USB.
"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
from pathlib import Path

from PIL import Image

from ..safety import Target, is_text_field
from ..types import Action, Element, Frame
from . import AskOwner, ScreenError
from .images import element_at, make_frame, to_jpeg
from .keys import parse_key
from .web import web_url

_SECRET = re.compile(r"pass(word|code)|passwort|kennwort|one.?time|\botp\b|\b2fa\b|\bpin\b|cvv|cvc|security code|sicherheitscode|card number|kartennummer", re.I)
_BUNDLE = re.compile(r"[a-z]{2,6}(\.[A-Za-z0-9-]+){2,}")
_HELP = {
    "DEVICE_LOCKED": "The iPhone is locked. Please unlock it.",
    "DEVICE_NOT_FOUND": "No iPhone was found. Check the cable or the Wi-Fi.",
    "CONTROL_LOCKED": "Another program is using the iPhone right now.",
    "PAUSED_BY_HUMAN": "agent-iphone is paused on the computer. Run: agent-iphone resume",
    "TIMEOUT": "The iPhone did not answer. It may be locked.",
}


class IPhoneScreen:
    kind = "iphone"

    def __init__(self, id: str = "iphone", name: str = "iPhone", *, command: str = "agent-iphone"):
        self.id, self.name = id, name
        self._command = command
        self._focused: Element | None = None
        self._elements: tuple[Element, ...] = ()
        self._running: asyncio.subprocess.Process | None = None

    async def _run(self, *args: str, data: list | None = None, seconds: float = 25) -> dict:
        """Start agent-iphone once. JSON goes in through stdin, so typed text is not in the process list."""
        program = shutil.which(self._command)
        if not program:
            raise ScreenError("agent-iphone is not installed on this computer. Install it with: cargo install agent-iphone")
        process = self._running = await asyncio.create_subprocess_exec(
            program, "--allow-control", *args,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        try:
            out, err = await asyncio.wait_for(process.communicate(json.dumps(data).encode() if data is not None else None), seconds)
        except asyncio.TimeoutError:
            raise ScreenError(_HELP["TIMEOUT"]) from None
        finally:
            self._running = None
            if process.returncode is None:
                process.kill()
        for raw in (out, err):  # results come on stdout, errors on stderr
            try:
                answer = json.loads(raw)
            except ValueError:
                continue
            if isinstance(answer, dict):
                return self._checked(answer)
        raise ScreenError("agent-iphone gave no answer that Skydive understands.")

    @staticmethod
    def _checked(answer: dict) -> dict:
        errors = [answer] if isinstance(answer.get("error"), str) else []
        errors += [item["error"] for item in answer.get("results") or [] if isinstance(item, dict) and isinstance(item.get("error"), dict)]
        if answer.get("ok") is not False and not errors:
            return answer
        code = str(next((e.get("error") for e in errors if e.get("error")), "FAILED"))
        if code == "APPROVAL_REQUIRED":
            raise AskOwner("agent-iphone wants the owner to agree to this step.")
        # Only the code: the message could repeat what was typed.
        raise ScreenError(_HELP.get(code, f"agent-iphone answered {re.sub(r'[^A-Z0-9_]', '', code)[:40] or 'with an error'}."))

    # --- look ---

    async def look(self) -> Frame:
        seen = await self._run("observe", "--output", "skydive.png")
        try:
            geometry = seen["geometry"]
            wide, high = geometry["width"], geometry["height"]
            with Image.open(Path(seen["screenshot_path"])) as image:
                jpeg = to_jpeg(image, 65, 1688)
        except (KeyError, TypeError, OSError) as error:
            raise ScreenError("agent-iphone gave no picture.") from error
        elements, self._focused = [], None
        for item in seen.get("elements") or []:
            try:
                bounds = item["bounds"]
                corners = (bounds["x"], bounds["y"], bounds["x"] + bounds["width"], bounds["y"] + bounds["height"])
                box = tuple(max(0, min(1000, round(value * 1000 / size))) for value, size in zip(corners, (wide, high, wide, high)))
                role, label = str(item.get("role") or ""), str(item.get("label") or "")[:120]
            except (KeyError, TypeError):
                continue
            if box[2] <= box[0] or box[3] <= box[1]:
                continue
            secret = "secure" in role.lower() or (is_text_field(role) and bool(_SECRET.search(f"{label} {item.get('identifier') or ''} {item.get('hint') or ''}")))
            element = Element(len(elements) + 1, role, label, box, secret)
            elements.append(element)
            if item.get("focused"):
                self._focused = element
        self._elements = tuple(elements)
        return make_frame(jpeg, self._elements)

    async def probe(self, action: Action) -> Target | None:
        """Uses the controls from the last look, which the hub takes right before."""
        if action.action not in ("tap", "double_tap", "long_press", "right_click", "drag", "type", "key"):
            return None
        x, y = (action.x2, action.y2) if action.action == "drag" else (action.x, action.y)
        around = " . ".join(e.label for e in self._elements if e.label)[:600]
        found = element_at(self._elements, x, y) if x is not None else self._focused
        if found is None:
            return Target(context=around, readable=False)
        return Target(found.label, found.role, found.secret, around)

    # --- do ---

    def halt(self) -> None:
        if self._running and self._running.returncode is None:
            self._running.terminate()

    async def do(self, action: Action) -> None:
        await self._act(action, False)

    async def do_approved(self, action: Action) -> None:
        await self._act(action, True)

    async def _act(self, action: Action, agreed: bool) -> None:
        if action.action == "wait":
            await asyncio.sleep((action.ms or 1000) / 1000)
            return
        steps = await self._steps(action)
        if agreed:
            steps = [step if step["action"] == "sleep" else {**step, "confirm_risky": True} for step in steps]
        await self._run("batch", "-", data=steps)

    async def _steps(self, action: Action) -> list[dict]:
        def point(x: int, y: int, more: str = "") -> dict:
            return {f"x{more}": min(0.999, x / 1000), f"y{more}": min(0.999, y / 1000)}

        kind = action.action
        here = {**point(action.x, action.y), "coord_space": "normalized"} if action.x is not None else {}
        match kind:
            case "tap" | "double_tap":
                return [{"action": kind, **here}]
            case "long_press" | "right_click":  # a phone has no right click; a long press opens the same menus
                return [{"action": "long_press", **here, "hold": (action.ms or 800) / 1000}]
            case "type":
                return ([{"action": "tap", **here}, {"action": "sleep", "seconds": 0.5}] if here else []) + [{"action": "type_text", "text": action.text}]
            case "key":
                modifiers, key = parse_key(action.text or "")
                if key == "home" and not modifiers:
                    return [{"action": "home"}]
                if key == "back":
                    return [{"action": "swipe", "direction": "back"}]
                return [{"action": "press_key", "key": "+".join([*modifiers, key])}]
            case "drag":
                return [{"action": "swipe", **here, **point(action.x2, action.y2, "2")}]
            case "scroll":
                x, y = (action.x, action.y) if here else (500, 500)
                # To see more of what is below, the finger moves up.
                ends = [max(80, min(920, value)) for value in (x + action.dx / 2, y + action.dy / 2, x - action.dx / 2, y - action.dy / 2)]
                return [{"action": "swipe", **point(ends[0], ends[1]), **point(ends[2], ends[3], "2"), "coord_space": "normalized"}]
            case "open":
                return [await self._open(action.text or "")]
        raise ScreenError(f"The iPhone has no action {kind}.")

    async def _open(self, text: str) -> dict:
        text = text.strip()
        if _BUNDLE.fullmatch(text) and not text.startswith("www."):
            return {"action": "launch_app", "bundle_id": text}
        if "://" in text or "." in text and " " not in text:
            return {"action": "open_url", "uri": web_url(text)}
        apps = (await self._run("apps", "--query", text[:60])).get("apps") or []
        exact = [app for app in apps if str(app.get("name", "")).lower() == text.lower()]
        if not apps:
            raise ScreenError("No app with that name was found on the iPhone.")
        return {"action": "launch_app", "bundle_id": (exact or apps)[0]["bundle_id"]}

    async def close(self) -> None:
        self.halt()
