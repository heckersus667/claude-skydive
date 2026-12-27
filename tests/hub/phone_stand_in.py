#!/usr/bin/env python3
"""A stand-in for the agent-iphone program, written for these tests from its documented output.

It is NOT agent-iphone. It only answers in the same shape, so the wrapper can be tested without a phone.
It writes every call to calls.jsonl next to SKYDIVE_STAND_IN.
"""
import json
import os
import sys
import time
from pathlib import Path

from PIL import Image

home = Path(os.environ["SKYDIVE_STAND_IN"])
arguments = sys.argv[1:]
data = json.load(sys.stdin) if "-" in arguments else None
with open(home / "calls.jsonl", "a", encoding="utf-8") as log:
    log.write(json.dumps({"arguments": arguments, "data": data}) + "\n")


def fail(code, exit_code):
    print(json.dumps({"ok": False, "error": code, "message": f"about: {json.dumps(data)}"}), file=sys.stderr)
    sys.exit(exit_code)


mode = (home / "mode").read_text() if (home / "mode").exists() else ""
assert arguments[0] == "--allow-control"
command = arguments[1]
if mode == "locked":
    fail("DEVICE_LOCKED", 3)
if mode == "slow":
    time.sleep(30)
if command == "observe":
    path = home / "skydive.png"
    Image.new("RGB", (590, 1278), "white").save(path)

    def element(number, role, label, x, y, w, h, **more):
        return {"ref": f"@e{number}", "role": role, "label": label, "bounds": {"x": x, "y": y, "width": w, "height": h}, "center": [x + w / 2, y + h / 2], **more}
    print(json.dumps({"ok": True, "observation_id": "o1", "screenshot_path": str(path), "geometry": {"width": 1000, "height": 2000, "orientation": "portrait"}, "elements": [
        element(1, "button", "Send", 800, 1800, 100, 100), element(2, "text_field", "Message", 100, 1800, 600, 100, focused=True),
        element(3, "secure_text_field", "Passcode", 100, 400, 800, 100), element(4, "button", "broken", 0, 0, 0, 0), {"ref": "@e5"},
    ]}, indent=2))
elif command == "apps":
    print(json.dumps({"ok": True, "count": 2, "apps": [{"bundle_id": "com.example.notesplus", "name": "Notes Plus"}, {"bundle_id": "com.example.notes", "name": "Notes"}]}))
elif command == "batch":
    results = []
    for step in data:
        if mode == "risky" and not step.get("confirm_risky") and step["action"] != "sleep":
            results.append({"step": 0, "error": {"ok": False, "error": "APPROVAL_REQUIRED", "message": f"risky {step}"}})
            print(json.dumps({"ok": False, "results": results}))
            sys.exit(3)
        results.append({"step": len(results), "result": {"ok": True}})
    print(json.dumps({"ok": True, "steps_executed": len(results), "results": results}))
