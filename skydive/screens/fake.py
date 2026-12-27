"""A made-up screen for tests and for trying the app without a real one."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from PIL import Image, ImageDraw

from ..types import Action, Element, Frame
from . import ScreenError
from .images import element_at, make_frame, to_jpeg


@dataclass
class FakeScreen:
    """A page is a list of (role, label). Tapping a label that is also a page name opens that page."""
    id: str = "fake"
    name: str = "Practice screen"
    pages: dict[str, list[tuple[str, str]]] = field(default_factory=lambda: {
        "Home": [("button", "Settings"), ("searchbox", "Search"), ("button", "Buy now"), ("textbox", "Password")],
        "Settings": [("button", "Home"), ("button", "Delete account"), ("button", "Next")],
    })
    page: str = "Home"
    done: list[Action] = field(default_factory=list)
    typed: dict[str, str] = field(default_factory=dict)
    slow: float = 0
    kind: str = "fake"
    _focus: str = ""

    def _elements(self) -> tuple[Element, ...]:
        return tuple(
            Element(n + 1, role, label, (100, 100 + 120 * n, 900, 180 + 120 * n), role == "textbox" and "password" in label.lower())
            for n, (role, label) in enumerate(self.pages[self.page])
        )

    async def look(self) -> Frame:
        image = Image.new("RGB", (390, 844), "white")
        draw = ImageDraw.Draw(image)
        draw.text((20, 20), self.page, fill="black")
        for e in self._elements():
            box = (e.box[0] * 390 // 1000, e.box[1] * 844 // 1000, e.box[2] * 390 // 1000, e.box[3] * 844 // 1000)
            draw.rectangle(box, outline="black", fill="#dde" if e.role == "button" else "white")
            shown = "*" * len(self.typed.get(e.label, "")) if e.secret else self.typed.get(e.label, "")
            draw.text((box[0] + 8, box[1] + 8), f"{e.label} {shown}", fill="black")
        return make_frame(to_jpeg(image, 80), self._elements())

    async def do(self, action: Action) -> None:
        if self.slow:
            await asyncio.sleep(self.slow)
        self.done.append(action)
        if action.x is not None:
            hit = element_at(self._elements(), action.x, action.y)
            self._focus = hit.label if hit and hit.role in ("textbox", "searchbox") else ""
            if action.action == "tap" and hit and hit.label in self.pages:
                self.page = hit.label
        if action.action == "type":
            if not self._focus:
                raise ScreenError("No field has the focus.")
            self.typed[self._focus] = self.typed.get(self._focus, "") + (action.text or "")

    async def close(self) -> None:
        pass
