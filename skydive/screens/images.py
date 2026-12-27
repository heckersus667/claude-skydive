"""Small picture helpers shared by the drivers and the hub."""
from __future__ import annotations

import io
import secrets
import time

from PIL import Image, ImageChops

from ..types import Action, Element, Frame

Image.MAX_IMAGE_PIXELS = 40_000_000


def new_id() -> str:
    return secrets.token_hex(5)


def to_jpeg(image: Image.Image, quality: int = 65, longest: int | None = None) -> bytes:
    if longest and max(image.size) > longest:
        image = image.copy()
        image.thumbnail((longest, longest))
    out = io.BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=quality)
    return out.getvalue()


def make_frame(jpeg: bytes, elements: tuple[Element, ...] = ()) -> Frame:
    with Image.open(io.BytesIO(jpeg)) as image:
        if image.format != "JPEG":
            raise ValueError("not a JPEG")
        width, height = image.size
    return Frame(new_id(), jpeg, width, height, time.time(), elements)


def small_enough(frame: Frame, limit: int) -> tuple[bytes, int, int]:
    """The same picture in at most `limit` bytes, for a chat that caps the size of a result."""
    if len(frame.jpeg) <= limit:
        return frame.jpeg, frame.width, frame.height
    with Image.open(io.BytesIO(frame.jpeg)) as image:
        image.load()
        for longest, quality in ((1400, 60), (1200, 55), (1000, 50), (840, 45), (640, 40), (480, 35)):
            data = to_jpeg(image, quality, longest)
            if len(data) <= limit:
                break
        with Image.open(io.BytesIO(data)) as shrunk:
            return data, *shrunk.size


def _grey(frame: Frame) -> Image.Image:
    with Image.open(io.BytesIO(frame.jpeg)) as image:
        return image.convert("L")


def _changed_share(one: Image.Image, two: Image.Image) -> float:
    """Share of pixels that clearly differ. JPEG noise stays below the step of 40."""
    difference = ImageChops.difference(one, two).point(lambda value: 255 if value > 40 else 0)
    return difference.histogram()[255] / max(1, one.width * one.height)


def calm(one: Frame, two: Frame) -> bool:
    """True when two frames show about the same picture."""
    if one.id == two.id or one.jpeg == two.jpeg:
        return True
    if (one.width, one.height) != (two.width, two.height):
        return False
    return _changed_share(_grey(one), _grey(two)) < 0.002


def element_at(elements: tuple[Element, ...], x: int, y: int) -> Element | None:
    """The smallest reported control under a point."""
    hits = [e for e in elements if e.box[0] <= x <= e.box[2] and e.box[1] <= y <= e.box[3]]
    return min(hits, key=lambda e: (e.box[2] - e.box[0]) * (e.box[3] - e.box[1]), default=None)


def _points(action: Action) -> list[tuple[int, int]]:
    points = []
    if action.x is not None and action.y is not None:
        points.append((action.x, action.y))
    if action.x2 is not None and action.y2 is not None:
        points.append((action.x2, action.y2))
    return points


def target_changed(seen: Frame, now: Frame, action: Action) -> str | None:
    """Why the place the action aims at is no longer what was seen, or None when it is the same."""
    if seen.id == now.id:
        return None
    points = _points(action)
    if (seen.width, seen.height) != (now.width, now.height):
        return "The screen has a different size now."
    if not points:
        # Typing and keys go to whatever has the focus, so the picture as a whole has to be the same.
        if action.action in ("type", "key") and _changed_share(_grey(seen), _grey(now)) > 0.25:
            return "The screen looks different now."
        return None
    before, after = _grey(seen), _grey(now)
    for x, y in points:
        old, new = element_at(seen.elements, x, y), element_at(now.elements, x, y)
        if seen.elements and now.elements:
            if (old is None) != (new is None) or (old and new and (old.role, old.label) != (new.role, new.label)):
                return "Something else is at that place now."
        px, py = x * before.width // 1000, y * before.height // 1000
        reach_x, reach_y = max(24, before.width * 6 // 100), max(16, before.height * 25 // 1000)
        area = (max(0, px - reach_x), max(0, py - reach_y), min(before.width, px + reach_x), min(before.height, py + reach_y))
        if _changed_share(before.crop(area), after.crop(area)) > 0.03:
            return "The picture around that place has changed."
    return None
