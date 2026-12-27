"""A pilot without a model. It reads the step with simple rules and looks for the words in the control list.

It is exact and repeatable, so it is used for tests, for demos, and as the bar the trained model has to beat.
It only works on screens that report their controls.
"""
from __future__ import annotations

import re

from skydive.pilot.prompt import KEYS, clean, words
from skydive.types import Action, Element, Frame, PilotStep

_QUOTED = r"[\"'“”„«‘‚]([^\"“”„«»‘’‚]+)[\"'“”«»‘’]"
_POINT = {
    "double_tap": r"double[- ]?(?:tap|click)(?: on)?|(?:doppeltippe|doppelklicke?)(?: auf)?",
    "long_press": r"long[- ]press(?: on)?|hold down|(?:halte|drücke lange auf)",
    "right_click": r"right[- ]?click(?: on)?|rechtsklicke?(?: auf)?",
    "tap": r"tap(?: on)?|click(?: on)?|press|choose|select|tippe?(?: auf)?|klicke?(?: auf)?|drücke?(?: auf)?|wähle",
}
_FILLER = {"the", "a", "an", "button", "link", "icon", "tab", "field", "box", "menu", "item", "row", "on", "in", "into",
           "at", "to", "of", "der", "die", "das", "den", "dem", "auf", "in", "ins", "knopf", "schaltfläche", "feld",
           "symbol", "link", "please", "bitte", "option", "entry", "eintrag", "im"}
_KEY_WORDS = {"return": "enter", "eingabetaste": "enter", "eingabe": "enter", "esc": "escape", "leertaste": "space",
              "page up": "page_up", "page down": "page_down"}
_FIELD_ROLES = {"textbox", "searchbox", "input", "textarea", "combobox", "field", "textfield", "searchfield", "textview",
                "securetextfield"}


def _match(target: str, elements: tuple[Element, ...], roles: set[str] | None = None) -> list[Element]:
    """Controls that fit the words best. More than one result means the step is unclear."""
    wanted = words(target) - _FILLER or words(target)
    if not wanted:
        return []
    pool = [e for e in elements if roles is None or e.role.lower() in roles]
    exact = [e for e in pool if words(e.label) - _FILLER == wanted]
    if exact:
        return exact
    return [e for e in pool if wanted <= words(e.label)]


class FakePilot:
    name = "fake"

    async def ready(self) -> bool:
        return True

    async def next_action(self, *, instruction: str, frame: Frame, history: list[Action]) -> PilotStep:
        action = self._decide(instruction.strip(), frame.elements, history)
        return PilotStep(action, 0.0 if action.action == "ask" else 1.0, raw=f"rule: {action.action}")

    def _decide(self, step: str, elements: tuple[Element, ...], history: list[Action]) -> Action:
        low = step.casefold()
        did = {a.action for a in history}

        def ask(text: str) -> Action:
            return Action("ask", text=clean(text, 200))

        def point(kind: str, target: str, roles: set[str] | None = None) -> Action:
            found = _match(target, elements, roles)
            if len(found) != 1:
                what = "I cannot find" if not found else f"{len(found)} things fit"
                return ask(f"{what}: {target}")
            x1, y1, x2, y2 = found[0].box
            return Action(kind, x=(x1 + x2) // 2, y=(y1 + y2) // 2)

        # type "text" in the field; tippe "text" in das Feld
        m = re.match(rf"(?:type|enter|write|fill in|tippe|gib|schreibe?)\s+{_QUOTED}\s*(?:ein\b)?\s*(.*)$", step, re.I)
        if m:
            text, where = m.group(1), re.sub(r"^(?:in(?:to|s)?|im|as|for)\b", "", m.group(2).strip(" ."), flags=re.I).strip()
            where = re.sub(r"\s+ein$", "", where)
            if "type" in did:
                return Action("done")
            if where and "tap" not in did:
                return point("tap", where, _FIELD_ROLES)
            return Action("type", text=text)

        m = re.match(r"(?:press|hit|drücke?)\s+(?:the\s+|die\s+)?([\w ]+?)(?:[- ](?:key|taste))?\.?$", low)
        if m:
            key = _KEY_WORDS.get(m.group(1), m.group(1).replace(" ", "_"))
            if key in KEYS and not _match(m.group(1), elements):
                return Action("done") if "key" in did else Action("key", text=key)

        m = re.match(r"(?:open|go to|öffne)\s+(\S+\.\S+?)\.?$", step, re.I)
        if m:
            return Action("done") if "open" in did else Action("open", text=m.group(1))

        m = re.match(r"(?:scroll|scrolle)\b.*?\b(down|up|left|right|runter|unten|hoch|oben|links|rechts)\b", low)
        if m:
            if "scroll" in did:
                return Action("done")
            dx, dy = {"down": (0, 500), "runter": (0, 500), "unten": (0, 500), "up": (0, -500), "hoch": (0, -500),
                      "oben": (0, -500), "left": (-500, 0), "links": (-500, 0), "right": (500, 0),
                      "rechts": (500, 0)}[m.group(1)]
            return Action("scroll", x=500, y=500, dx=dx, dy=dy)

        if re.match(r"(?:wait|warte)\b", low):
            return Action("done") if "wait" in did else Action("wait", ms=1000)

        for kind, verbs in _POINT.items():
            m = re.match(rf"(?:please\s+|bitte\s+)?(?:{verbs})\s+(.+?)\.?$", step, re.I)
            if m:
                if kind in did:
                    return Action("done")
                quoted = re.search(_QUOTED, m.group(1))
                return point(kind, quoted.group(1) if quoted else m.group(1))
        return ask(f"I do not understand this step: {step}")
