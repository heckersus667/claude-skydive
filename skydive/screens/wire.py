"""Actions and frames on the wire: JSON for actions, a small binary frame for pictures."""
from __future__ import annotations

import json
import struct
from dataclasses import asdict

from ..types import ACTIONS, Action, Element, Frame

MAX_TEXT = 4000
_NEEDS_POINT = {"tap", "double_tap", "long_press", "right_click"}
_NEEDS_TEXT = {"type", "key", "open"}


class BadAction(ValueError):
    pass


def _whole(data: dict, name: str, low: int, high: int) -> int | None:
    value = data.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        raise BadAction(f"{name} must be a number")
    if not low <= value <= high:
        raise BadAction(f"{name} must be between {low} and {high}")
    return round(value)


def action_from(data: dict) -> Action:
    """Check an action that came from outside and build it."""
    if not isinstance(data, dict):
        raise BadAction("action must be an object")
    kind = data.get("action")
    if kind not in ACTIONS:
        raise BadAction("unknown action, use one of: " + ", ".join(ACTIONS))
    text = data.get("text")
    if text is not None and (not isinstance(text, str) or len(text) > MAX_TEXT):
        raise BadAction(f"text must be a string of at most {MAX_TEXT} characters")
    action = Action(
        action=kind,
        **{name: _whole(data, name, 0, 1000) for name in ("x", "y", "x2", "y2")},
        **{name: _whole(data, name, -3000, 3000) or 0 for name in ("dx", "dy")},
        text=text,
        ms=_whole(data, "ms", 0, 10_000),
    )
    check_action(action)
    return action


def check_action(action: Action) -> None:
    kind = action.action
    if (action.x is None) != (action.y is None) or (action.x2 is None) != (action.y2 is None):
        raise BadAction("give both x and y")
    if kind in _NEEDS_POINT and action.x is None:
        raise BadAction(f"{kind} needs x and y")
    if kind == "drag" and (action.x is None or action.x2 is None):
        raise BadAction("drag needs x, y, x2 and y2")
    if kind in _NEEDS_TEXT and not action.text:
        raise BadAction(f"{kind} needs text")
    if kind == "scroll" and not (action.dx or action.dy):
        raise BadAction("scroll needs dx or dy")


def action_dict(action: Action) -> dict:
    return {key: value for key, value in asdict(action).items() if value is not None and not (key in ("dx", "dy") and value == 0)}


def element_dict(element: Element) -> dict:
    data = {"id": element.id, "role": element.role, "label": element.label, "box": list(element.box)}
    if element.secret:
        data["secret"] = True
    return data


def element_from(data: dict) -> Element:
    box = tuple(max(0, min(1000, int(value))) for value in data["box"])
    if len(box) != 4:
        raise ValueError("bad box")
    return Element(int(data["id"]), str(data["role"])[:40], str(data["label"])[:200], box, bool(data.get("secret")))


def pack(header: dict, jpeg: bytes) -> bytes:
    """4-byte big-endian header length, JSON header, JPEG."""
    head = json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode()
    return struct.pack(">I", len(head)) + head + jpeg


def unpack(data: bytes) -> tuple[dict, bytes]:
    if len(data) < 4:
        raise ValueError("short frame")
    (size,) = struct.unpack(">I", data[:4])
    if size > 1_000_000 or 4 + size > len(data):
        raise ValueError("bad header length")
    header = json.loads(data[4 : 4 + size])
    if not isinstance(header, dict):
        raise ValueError("bad header")
    return header, data[4 + size :]


def frame_header(screen: str, frame: Frame) -> dict:
    return {"screen": screen, "frame_id": frame.id, "w": frame.width, "h": frame.height, "mime": "image/jpeg"}
