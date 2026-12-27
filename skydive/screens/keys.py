"""One set of key names for all screens. Names are not case sensitive; join keys with +, like ctrl+a."""
from __future__ import annotations

from . import ScreenError

_ALIASES = {
    "return": "enter", "escape": "esc", "del": "delete", "spacebar": "space", " ": "space",
    "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right",
    "arrow_up": "up", "arrow_down": "down", "arrow_left": "left", "arrow_right": "right",
    "page_up": "pageup", "page_down": "pagedown", "pgup": "pageup", "pgdn": "pagedown",
    "control": "ctrl", "command": "cmd", "meta": "cmd", "win": "cmd", "windows": "cmd", "super": "cmd",
    "option": "alt", "opt": "alt",
}
MODIFIERS = ("ctrl", "alt", "shift", "cmd")
NAMED = {
    "enter", "esc", "tab", "space", "backspace", "delete", "up", "down", "left", "right",
    "pageup", "pagedown", "home", "end", "back", "forward", "reload", *(f"f{n}" for n in range(1, 13)),
}


def parse_key(name: str) -> tuple[list[str], str]:
    """'Ctrl+Shift+T' -> (['ctrl', 'shift'], 't')."""
    raw = name.strip()
    parts = ["+"] if raw == "+" else [p for p in raw.replace("++", "+plus").split("+") if p]
    parts = [_ALIASES.get(p.strip().lower() or " ", p.strip().lower()) for p in parts]
    if not parts:
        raise ScreenError("That is not a key name.")
    *modifiers, key = parts
    key = "+" if key == "plus" else key
    if any(m not in MODIFIERS for m in modifiers) or not (key in NAMED or key in MODIFIERS or len(key) == 1):
        raise ScreenError("Unknown key. Use names like enter, esc, tab, backspace, up, ctrl+a.")
    return modifiers, key
