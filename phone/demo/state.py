"""What the pretend hub knows and does: screens made of still pictures, a tiny pilot, approvals."""
from __future__ import annotations

import json
import secrets
import threading
import time
from pathlib import Path

HERE = Path(__file__).parent
KINDS = {"browser": "Cloud browser", "iphone": "iPhone", "desktop": "PC or Mac"}
FIRST_SCENE = {"browser": "browser-start", "desktop": "desktop-home", "iphone": "iphone-home"}


class Refused(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class Demo:
    """All state sits behind one lock. `tell(message)` and `show(screen)` reach the open pages."""

    def __init__(self, *, step_seconds: float = 0.9, pair_seconds: float = 6.0, story: bool = False):
        self.scenes = json.loads((HERE / "scenes.json").read_text("utf-8"))
        self.lock = threading.RLock()
        self.step_seconds = step_seconds
        self.pair_seconds = pair_seconds
        self.mode = "ask"
        self.stopped = False
        self.claude = {"connected": False, "last_seen": None}
        self.screens: dict[str, dict] = {}
        self.approvals: dict[str, dict] = {}
        self.events: list[dict] = []
        self.tell = lambda message: None
        self.show = lambda screen: None
        self.calls: list[tuple] = []       # what the page asked for, for tests
        self._answers: dict[str, bool] = {}
        self._answered = threading.Condition(self.lock)
        self._run = 0                      # goes up with every stop, so running work notices
        self._story = story
        self.add_screen("browser", "Cloud browser", "browser")
        self.add_screen("desktop", "Office PC", "desktop")

    # ---- reading ----
    def state(self) -> dict:
        with self.lock:
            public = ("id", "name", "kind", "online", "width", "height", "busy")
            return {
                "version": "demo-1", "mode": self.mode, "stopped": self.stopped,
                "screens": [{**{key: s[key] for key in public}, "stopped": self.stopped or s["stopped"]} for s in self.screens.values()],
                "pilot": {"name": "Demo pilot (fake)", "ready": True}, "claude": dict(self.claude),
                "approvals": list(self.approvals.values()),
            }

    def frame(self, screen: str) -> tuple[dict, bytes] | None:
        with self.lock:
            s = self.screens.get(screen)
            if not s or not s["online"]:
                return None
            scene = self.scenes[s["scene"]]
            header = {"screen": screen, "frame_id": f"{s['scene']}-{s['shots']}", "w": scene["w"], "h": scene["h"], "mime": "image/jpeg"}
            return header, (HERE / scene["file"]).read_bytes()

    # ---- small changes ----
    def push_state(self) -> None:
        self.tell({"type": "state", "state": self.state()})

    def event(self, screen: str | None, who: str, text: str) -> None:
        with self.lock:
            event = {"id": secrets.token_hex(4), "ts": time.time(), "screen": screen, "who": who, "text": text}
            self.events = [*self.events[-49:], event]
        self.tell({"type": "event", "event": event})

    def add_screen(self, kind: str, name: str, screen: str | None = None) -> dict:
        screen = screen or f"{kind}-{secrets.token_hex(3)}"
        scene = self.scenes[FIRST_SCENE[kind]]
        with self.lock:
            self.screens[screen] = {
                "id": screen, "name": name, "kind": kind, "online": True, "width": scene["w"], "height": scene["h"],
                "busy": False, "stopped": False, "scene": FIRST_SCENE[kind], "shots": 0,
            }
        self.push_state()
        return self.screens[screen]

    def remove_screen(self, screen: str) -> None:
        with self.lock:
            name = self._screen(screen)["name"]
            del self.screens[screen]
        self.event(None, "you", f"Removed {name}")
        self.push_state()

    def set_mode(self, mode: str) -> None:
        if mode not in ("ask", "auto"):
            raise Refused(400, "mode must be ask or auto")
        self.mode = mode
        self.event(None, "you", "Mode: ask first" if mode == "ask" else "Mode: automatic. Buying, paying, signing in and secrets still ask.")
        self.push_state()

    def cut_off_claude(self) -> None:
        self.claude = {**self.claude, "connected": False}
        self.event(None, "you", "Took Claude's access away")
        self.push_state()

    def pair(self, kind: str, name: str, address: str) -> dict:
        if kind not in ("desktop", "iphone"):
            raise Refused(400, "kind must be desktop or iphone")
        code = "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(8))

        def arrive() -> None:
            time.sleep(self.pair_seconds)
            self.add_screen(kind, name or KINDS[kind])
            self.event(None, "hub", f"{name or KINDS[kind]} is paired")

        threading.Thread(target=arrive, daemon=True).start()
        return {"code": code, "expires_in": 600, "command": f"python -m skydive.host --hub {address} --pair {code} --screen {kind}"}

    # ---- stop ----
    def stop(self, screen: str | None = None) -> None:
        with self.lock:
            self._run += 1
            if screen:
                self._screen(screen)["stopped"] = True
            else:
                self.stopped = True
            for s in self.screens.values():
                if screen in (None, s["id"]):
                    s["busy"] = False
            self.approvals = {k: a for k, a in self.approvals.items() if screen and a["screen"] != screen}
            self._answered.notify_all()
        self.event(screen, "you", "Stop" if screen else "Stop everything")
        self.push_state()

    def resume(self, screen: str | None = None) -> None:
        with self.lock:
            if screen:
                self._screen(screen)["stopped"] = False
            else:
                self.stopped = False
                for s in self.screens.values():
                    s["stopped"] = False
        self.event(screen, "you", "Go on")
        self.push_state()

    def _screen(self, screen: str) -> dict:
        if screen not in self.screens:
            raise Refused(404, "This screen does not exist.")
        return self.screens[screen]

    def _ready(self, screen: str) -> dict:
        s = self._screen(screen)
        if self.stopped or s["stopped"]:
            raise Refused(409, "Stopped. Tap Resume first.")
        if not s["online"]:
            raise Refused(409, "This screen is not connected.")
        return s

    # ---- acting ----
    def _spot(self, s: dict, x: int, y: int) -> dict | None:
        for spot in self.scenes[s["scene"]]["spots"]:
            x1, y1, x2, y2 = spot["box"]
            if x1 <= x <= x2 and y1 <= y <= y2:
                return spot
        return None

    def _go(self, s: dict, scene: str | None) -> None:
        with self.lock:
            s["scene"] = scene or s["scene"]
            s["shots"] += 1
        self.show(s["id"])

    def act(self, screen: str, action: dict) -> None:
        """The owner's own touch."""
        s = self._ready(screen)
        kind = action.get("action")
        if kind in ("tap", "double_tap", "long_press", "right_click"):
            spot = self._spot(s, action["x"], action["y"])
            self.event(screen, "you", f"Tap \"{spot['label']}\"" if spot else f"Tap at {action['x']}, {action['y']}")
            self._go(s, spot and spot.get("go"))
        elif kind == "type":
            self.event(screen, "you", f"Type {len(action['text'])} characters")
        elif kind == "key":
            self.event(screen, "you", f"Press {action['text']}")
        elif kind == "scroll":
            if max(abs(action.get("dx") or 0), abs(action.get("dy") or 0)) > 3000:
                raise Refused(400, "That scroll is too far.")
            self.event(screen, "you", "Scroll " + ("down" if action.get("dy", 0) > 0 else "up"))
        elif kind == "open":
            self.event(screen, "you", f"Open {action['text']}")
            self._go(s, FIRST_SCENE[s["kind"]])
        elif kind == "drag":
            self.event(screen, "you", f"Drag from {action['x']}, {action['y']} to {action['x2']}, {action['y2']}")
        else:
            raise Refused(400, "unknown action")

    def fly(self, screen: str, steps: list[str], who: str = "you") -> dict:
        s = self._ready(screen)
        if s["busy"]:
            raise Refused(409, "The pilot is still working on this screen.")
        with self.lock:
            s["busy"] = True
            run = self._run
        self.event(screen, who, f"Asked the pilot for {len(steps)} step{'s' if len(steps) > 1 else ''}")
        self.push_state()
        done = []
        try:
            for number, step in enumerate(steps):
                left = steps[number:]
                if self._pause(run):
                    return {"status": "stopped", "did": done, "steps_left": left}
                spot = self._find(s, step)
                if not spot:
                    question = f"I cannot find: {step}"
                    self.event(screen, "pilot", "Asks Claude for help")
                    return {"status": "need_claude", "question": question, "did": done, "steps_left": left}
                if spot.get("ask"):
                    if not self._approved(s, spot, run):
                        answer = {"did": done, "steps_left": left}
                        if self._run != run:
                            return {"status": "stopped", **answer}
                        return {"status": "need_claude", "question": "The owner said no.", **answer}
                self.event(screen, "pilot", f"Tap \"{spot['label']}\"")
                done.append(spot["label"])
                self._go(s, spot.get("go"))
            return {"status": "done", "did": done, "steps_left": []}
        finally:
            with self.lock:
                if self._run == run:
                    s["busy"] = False
            self.push_state()

    def _pause(self, run: int) -> bool:
        with self.lock:
            self._answered.wait_for(lambda: self._run != run, self.step_seconds)
            return self._run != run

    def _find(self, s: dict, step: str) -> dict | None:
        words = step.lower()
        spots = [spot for spot in self.scenes[s["scene"]]["spots"] if any(w in words for w in spot["words"])]
        return max(spots, key=lambda spot: max(len(w) for w in spot["words"] if w in words), default=None)

    def _approved(self, s: dict, spot: dict, run: int) -> bool:
        x1, y1, x2, y2 = spot["box"]
        approval = {
            "id": secrets.token_hex(4), "screen": s["id"], "text": spot["ask"], "ts": time.time(),
            "action": {"action": "tap", "x": (x1 + x2) // 2, "y": (y1 + y2) // 2},
        }
        with self.lock:
            self.approvals[approval["id"]] = approval
        self.event(s["id"], "hub", f"Asks you: {spot['ask']}")
        self.tell({"type": "approval", "approval": approval})
        self.push_state()
        with self.lock:
            self._answered.wait_for(lambda: self._run != run or approval["id"] in self._answers, 600)
            self.approvals.pop(approval["id"], None)
            return self._answers.pop(approval["id"], False) and self._run == run

    def answer(self, approval: str, allow: bool) -> None:
        with self.lock:
            if approval not in self.approvals:
                raise Refused(409, "This question is no longer open.")
            screen = self.approvals.pop(approval)["screen"]
            self._answers[approval] = allow
            self._answered.notify_all()
        self.event(screen, "you", "Said yes" if allow else "Said no")
        self.push_state()

    # ---- a short story, so the first look is not empty ----
    def start_story(self) -> None:
        with self.lock:
            if not self._story:
                return
            self._story = False
        threading.Thread(target=self._tell_story, daemon=True).start()

    def _tell_story(self) -> None:
        time.sleep(4)
        self.claude = {"connected": True, "last_seen": time.time()}
        self.event("browser", "claude", "Looked")
        time.sleep(1.5)
        try:
            self.fly("browser", ["open the shop", "buy the jacket"], who="claude")
        except Refused:
            pass
