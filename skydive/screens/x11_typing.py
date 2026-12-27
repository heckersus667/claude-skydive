"""Types any text on an X11 screen, also umlauts, emoji and other scripts.

The keyboard layout only holds a few characters. For the others, unused keys get a new meaning for a moment.
All of them are set first and then used, because programs need a little time to notice the new keys.
"""
from __future__ import annotations

from typing import Callable, Iterator


def _keysym(character: str) -> int:
    code = ord(character)
    return code if 0x20 <= code <= 0x7E or 0xA0 <= code <= 0xFF else 0x01000000 + code


def _pieces(text: str, known: dict, room: int) -> Iterator[str]:
    """Cut the text so that no piece needs more than `room` new keys."""
    piece, new = "", set()
    for character in text:
        if character not in known and character not in new and len(new) == room:
            yield piece
            piece, new = "", set()
        if character not in known:
            new.add(character)
        piece += character
    if piece:
        yield piece


def type_text(text: str, pause: Callable[[float], None]) -> None:
    """pause(seconds) may raise to stop. The keys always get their old meaning back."""
    from Xlib import XK, X, display
    from Xlib.ext import xtest

    screen = display.Display()
    try:
        first = screen.display.info.min_keycode
        table = screen.get_keyboard_mapping(first, screen.display.info.max_keycode - first + 1)
        shift = screen.keysym_to_keycode(XK.XK_Shift_L)
        spare = [first + n for n, symbols in enumerate(table) if not any(symbols)][-40:]
        known: dict[str, tuple[int, bool]] = {}  # character: key, with shift
        for n, symbols in enumerate(table):
            for level in (0, 1):
                symbol = symbols[level] if level < len(symbols) else 0
                if 0x20 <= symbol <= 0x7E or 0xA0 <= symbol <= 0xFF:
                    known.setdefault(chr(symbol), (first + n, level == 1))
        known["\n"] = screen.keysym_to_keycode(XK.XK_Return), False
        known["\t"] = screen.keysym_to_keycode(XK.XK_Tab), False
        if not spare:
            raise OSError("no unused keys on this keyboard")

        def press(key: int, shifted: bool) -> None:
            if shifted:
                xtest.fake_input(screen, X.KeyPress, shift)
            xtest.fake_input(screen, X.KeyPress, key)
            xtest.fake_input(screen, X.KeyRelease, key)
            if shifted:
                xtest.fake_input(screen, X.KeyRelease, shift)
            screen.sync()

        for piece in _pieces(text.replace("\r\n", "\n").replace("\r", "\n"), known, len(spare)):
            new = dict(zip(dict.fromkeys(c for c in piece if c not in known), spare))
            try:
                for character, key in new.items():
                    screen.change_keyboard_mapping(key, [(_keysym(character),) * 4])
                screen.sync()
                if new:
                    pause(0.25)
                for character in piece:
                    press(*known.get(character, (new.get(character), False)))
                    pause(0.008)
                if new:
                    pause(0.25)  # the program must read the last keys before they change back
            finally:
                for key in new.values():
                    screen.change_keyboard_mapping(key, [(0,) * 4])
                screen.sync()
    finally:
        screen.close()
