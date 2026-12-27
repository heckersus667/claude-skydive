"""What Windows and macOS say about the controls on screen, for the safety check and for the pilot.

Linux has no reader here, so the hub treats a Linux desktop as unreadable and asks more often.
Every function may fail; the caller then also treats the screen as unreadable.
"""
from __future__ import annotations

import sys
import time

from ..safety import Target

Found = tuple[str, str, tuple[float, float, float, float], bool]  # role, label, box in screen units, secret
_LIMIT, _SECONDS = 150, 0.8


def supported() -> bool:
    return sys.platform in ("win32", "darwin")


# --- Windows (UI Automation) ---

_WINDOWS_ROLES = {
    "ButtonControl": "button", "HyperlinkControl": "link", "EditControl": "textbox", "CheckBoxControl": "checkbox",
    "ComboBoxControl": "combobox", "ListItemControl": "option", "MenuItemControl": "menuitem", "RadioButtonControl": "radio",
    "TabItemControl": "tab", "TreeItemControl": "treeitem", "SplitButtonControl": "button", "SliderControl": "slider",
}


def _windows_target(control, auto) -> Target | None:
    if control is None:
        return None
    role = _WINDOWS_ROLES.get(control.ControlTypeName, "")
    window = control.GetTopLevelControl()
    names = [window.Name] if window else []
    group = control.GetParentControl()
    if group:
        names += [child.Name for child in group.GetChildren()[:15]]
    # A plain pane with no name is a picture to us: a game, a canvas, a remote desktop.
    readable = bool(role or control.Name)
    return Target(control.Name[:80], role, bool(role == "textbox" and control.IsPassword), " . ".join(n for n in names if n)[:400], readable)


def _windows(call: str, *args):
    import uiautomation as auto

    with auto.UIAutomationInitializerInThread():
        if call == "at":
            return _windows_target(auto.ControlFromPoint(*map(int, args)), auto)
        if call == "focused":
            return _windows_target(auto.GetFocusedControl(), auto)
        found: list[Found] = []
        end = time.monotonic() + _SECONDS
        for control, _ in auto.WalkControl(auto.GetForegroundControl(), maxDepth=14):
            if len(found) >= _LIMIT or time.monotonic() > end:
                break
            role = _WINDOWS_ROLES.get(control.ControlTypeName)
            if role and not control.IsOffscreen:
                box = control.BoundingRectangle
                secret = role == "textbox" and bool(control.IsPassword)
                found.append((role, control.Name[:80], (box.left, box.top, box.right, box.bottom), secret))
        return found


# --- macOS (Accessibility) ---

_MAC_ROLES = {
    "AXButton": "button", "AXLink": "link", "AXTextField": "textbox", "AXTextArea": "textbox", "AXSecureTextField": "textbox",
    "AXCheckBox": "checkbox", "AXRadioButton": "radio", "AXPopUpButton": "combobox", "AXComboBox": "combobox",
    "AXMenuItem": "menuitem", "AXMenuBarItem": "menuitem", "AXMenuButton": "button", "AXSlider": "slider", "AXSearchField": "searchbox",
}


def _mac(call: str, *args):
    import ApplicationServices as ax
    from AppKit import NSWorkspace

    def get(element, name):
        error, value = ax.AXUIElementCopyAttributeValue(element, name, None)
        return value if error == 0 else None

    def name_of(element) -> str:
        for key in ("AXTitle", "AXDescription", "AXPlaceholderValue", "AXHelp"):
            text = get(element, key)
            if isinstance(text, str) and text.strip():
                return text.strip()[:80]
        return ""

    def role_of(element) -> tuple[str, bool]:
        raw, sub = str(get(element, "AXRole") or ""), str(get(element, "AXSubrole") or "")
        return _MAC_ROLES.get(sub) or _MAC_ROLES.get(raw, ""), "AXSecureTextField" in (raw, sub)

    def target(element) -> Target | None:
        if element is None:
            return None
        role, secret = role_of(element)
        name, parent = name_of(element), get(element, "AXParent")
        around = [name_of(child) for child in (get(parent, "AXChildren") or [])[:15]] if parent else []
        window = get(element, "AXWindow")
        around.append(name_of(window) if window else "")
        return Target(name, role, secret, " . ".join(n for n in around if n)[:400], bool(role or name))

    if call == "at":
        error, element = ax.AXUIElementCopyElementAtPosition(ax.AXUIElementCreateSystemWide(), float(args[0]), float(args[1]), None)
        return target(element if error == 0 else None)
    if call == "focused":
        return target(get(ax.AXUIElementCreateSystemWide(), "AXFocusedUIElement"))

    app = ax.AXUIElementCreateApplication(NSWorkspace.sharedWorkspace().frontmostApplication().processIdentifier())
    found: list[Found] = []
    todo, end = [get(app, "AXFocusedWindow") or app], time.monotonic() + _SECONDS
    while todo and len(found) < _LIMIT and time.monotonic() < end:
        element = todo.pop(0)
        role, secret = role_of(element)
        if role:
            ok1, point = ax.AXValueGetValue(get(element, "AXPosition"), ax.kAXValueCGPointType, None)
            ok2, size = ax.AXValueGetValue(get(element, "AXSize"), ax.kAXValueCGSizeType, None)
            if ok1 and ok2:
                found.append((role, name_of(element), (point.x, point.y, point.x + size.width, point.y + size.height), secret))
        todo.extend(get(element, "AXChildren") or [])
    return found


def _call(call: str, *args):
    return _windows(call, *args) if sys.platform == "win32" else _mac(call, *args)


def controls() -> list[Found]:
    return _call("list") if supported() else []


def at(x: float, y: float) -> Target | None:
    return _call("at", x, y) if supported() else None


def focused() -> Target | None:
    return _call("focused") if supported() else None
