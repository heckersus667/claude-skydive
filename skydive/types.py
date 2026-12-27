from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Protocol

ACTIONS = ("tap", "double_tap", "long_press", "right_click", "type", "key", "scroll", "drag", "open", "wait", "done", "ask")

@dataclass(frozen=True)
class Action:
    """One step. x, y, x2, y2 are 0-1000, relative to the frame, so they do not depend on resolution."""
    action: str
    x: int | None = None
    y: int | None = None
    x2: int | None = None
    y2: int | None = None
    dx: int = 0
    dy: int = 0
    text: str | None = None      # type: text; key: key name; open: URL or app name; ask: question; done: note
    ms: int | None = None        # wait, long_press

@dataclass(frozen=True)
class Element:
    """A control the screen reports itself (DOM or accessibility tree). Box is 0-1000."""
    id: int
    role: str
    label: str
    box: tuple[int, int, int, int]
    secret: bool = False         # password-like field: its value is never read

@dataclass(frozen=True)
class Frame:
    id: str
    jpeg: bytes
    width: int
    height: int
    ts: float
    elements: tuple[Element, ...] = ()

@dataclass(frozen=True)
class PilotStep:
    action: Action
    confidence: float            # 0-1
    raw: str = ""
    ms: int = 0

class Screen(Protocol):
    id: str
    name: str
    kind: str                    # browser | iphone | desktop | fake
    async def look(self) -> Frame: ...
    async def do(self, action: Action) -> None: ...
    async def close(self) -> None: ...

class Pilot(Protocol):
    name: str
    async def ready(self) -> bool: ...
    async def next_action(self, *, instruction: str, frame: Frame, history: list[Action]) -> PilotStep: ...
