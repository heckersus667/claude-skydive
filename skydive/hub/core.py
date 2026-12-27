"""The hub itself: the screens, who may do what, and every single step that touches a screen.

There is one door to a screen: perform(). Claude, the pilot, the owner and an approved step all go
through it, so the Stop button, the check for a changed screen and the safety rules are in one place.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import shutil
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field

from .. import __version__
from ..safety import Target, Verdict, check, describe, is_text_field
from ..screens import AskOwner, ScreenError
from ..screens.browser import BrowserScreen
from ..screens.images import element_at, target_changed
from ..screens.remote import OFFLINE, RemoteScreen
from ..screens.wire import action_dict
from ..types import Action, Frame, Pilot, Screen
from .config import Config
from .store import Store, hashed

log = logging.getLogger("skydive")

APPROVAL_SECONDS = 600
PAIR_SECONDS = 600
OWN_TAP_SECONDS = 3
KEPT_FRAMES = 20
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


class Stopped(Exception):
    """The owner pressed Stop, or somebody cancelled the job."""


class Changed(Exception):
    def __init__(self, why: str):
        super().__init__(why)
        self.why = why


class Busy(Exception):
    pass


class Refused(Exception):
    """A request from the web app that can not be done now. The text is shown to the owner."""


@dataclass
class Approval:
    id: str
    screen: str
    text: str
    action: Action
    frame: Frame
    label: str
    who: str
    ts: float
    state: str = "waiting"          # waiting | allowed | denied
    done: bool = False              # the hub carried it out
    note: str = ""
    answered: asyncio.Event = field(default_factory=asyncio.Event)

    def public(self) -> dict:
        action = action_dict(self.action)
        if self.action.action == "type":
            action["text"] = f"({len(self.action.text or '')} characters)"
        return {"id": self.id, "screen": self.screen, "text": self.text, "action": action, "ts": self.ts}


class NeedApproval(Exception):
    def __init__(self, approval: Approval):
        super().__init__(approval.text)
        self.approval = approval


@dataclass(eq=False)
class Slot:
    """One screen and what the hub knows about it."""
    screen: Screen
    frame: Frame | None = None
    looked: float = 0
    look_time: float = 0.3
    given: OrderedDict[str, Frame] = field(default_factory=OrderedDict)   # frames that Claude or the owner was shown
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    jobs: set[asyncio.Task] = field(default_factory=set)
    stopped: bool = False
    last_target: Target | None = None
    unfinished: tuple[str, list[Action]] | None = None                    # a step to go on with, and what was done for it
    streamer: asyncio.Task | None = None

    @property
    def id(self) -> str:
        return self.screen.id

    @property
    def online(self) -> bool:
        return getattr(self.screen, "online", True)

    @property
    def real(self) -> bool:
        """A device that could also show the owner's own web app."""
        return self.screen.kind not in ("browser", "fake")

    def give(self, frame: Frame) -> Frame:
        self.given[frame.id] = frame
        self.given.move_to_end(frame.id)
        while len(self.given) > KEPT_FRAMES:
            self.given.popitem(last=False)
        return frame


class Hub:
    def __init__(self, config: Config, store: Store, pilot: Pilot):
        self.config, self.store, self.pilot = config, store, pilot
        self.slots: dict[str, Slot] = {}
        self.approvals: dict[str, Approval] = {}
        self.events: deque[dict] = deque(maxlen=200)
        self.stopped = bool(store["settings"].get("stopped"))  # Stop also holds after a restart
        self.pilot_ready = False
        self.claude_seen: float | None = None
        self.claude_connected = lambda: False
        self.guis: set = set()                 # open web apps, see sockets.py
        self._event_number = 0
        self._pairs: dict[str, dict] = {}
        self._real_steps = 0
        self._real_step_end = float("-inf")
        self._ticker: asyncio.Task | None = None
        for id, saved in store["browsers"].items():
            self._add(self._browser(id, saved["name"], saved.get("url")))
        for saved in store["hosts"].values():
            self._add(RemoteScreen(saved["id"], saved["name"], saved["kind"]))

    # --- life ---

    async def start(self) -> None:
        if self.config.start_browser and not self.slots:
            self.add_browser("Cloud browser", None)
        self._ticker = asyncio.create_task(self._tick())

    async def close(self) -> None:
        if self._ticker:
            self._ticker.cancel()
        for slot in list(self.slots.values()):
            if slot.streamer:
                slot.streamer.cancel()
            with contextlib.suppress(Exception):
                await slot.screen.close()

    async def _tick(self) -> None:
        while True:
            try:
                ready = await asyncio.wait_for(self.pilot.ready(), 5)
            except Exception:
                ready = False
            if ready != self.pilot_ready:
                self.pilot_ready = ready
                self.changed()
            for approval in list(self.approvals.values()):
                if approval.state == "waiting" and time.time() - approval.ts > APPROVAL_SECONDS:
                    self._answer(approval, "denied", "The owner did not answer in time.")
            await asyncio.sleep(5)

    # --- what the web app sees ---

    @property
    def mode(self) -> str:
        return self.store["settings"].get("mode", "ask")

    def set_mode(self, mode: str) -> None:
        if mode not in ("ask", "auto"):
            raise Refused("The mode is ask or auto.")
        self.store["settings"]["mode"] = mode
        self.store.save()
        self.event(None, "you", "Mode: ask first" if mode == "ask" else "Mode: automatic. Buying, paying, signing in and secrets still ask.")
        self.changed()

    def state(self) -> dict:
        return {
            "version": __version__,
            "mode": self.mode,
            "stopped": self.stopped,
            "screens": [
                {
                    "id": slot.id, "name": slot.screen.name, "kind": slot.screen.kind, "online": slot.online,
                    "width": slot.frame.width if slot.frame else 0, "height": slot.frame.height if slot.frame else 0,
                    "busy": bool(slot.jobs), "stopped": self.stopped or slot.stopped,
                }
                for slot in self.slots.values()
            ],
            "pilot": {"name": self.pilot.name, "ready": self.pilot_ready},
            "claude": {"connected": self.claude_connected(), "last_seen": self.claude_seen},
            "approvals": [a.public() for a in self.approvals.values() if a.state == "waiting"],
        }

    def event(self, screen: str | None, who: str, text: str) -> None:
        """One line for the owner. Never pass typed text in here."""
        self._event_number += 1
        event = {"id": self._event_number, "ts": time.time(), "screen": screen, "who": who, "text": text}
        self.events.append(event)
        for gui in self.guis:
            gui.tell({"type": "event", "event": event})

    def changed(self) -> None:
        for gui in self.guis:
            gui.state_changed()

    # --- screens ---

    def slot(self, screen: str) -> Slot:
        slot = self.slots.get(screen)
        if slot is None:
            raise ScreenError("There is no screen with this id. Use list_screens to see them.")
        return slot

    def _add(self, screen: Screen) -> Slot:
        slot = self.slots[screen.id] = Slot(screen, stopped=screen.id in self.store["settings"].get("stopped_screens", []))
        return slot

    def add_screen(self, screen: Screen) -> Slot:
        slot = self._add(screen)
        self.changed()
        return slot

    def _browser(self, id: str, name: str, url: str | None) -> BrowserScreen:
        return BrowserScreen(
            id, name, url, profile=self.config.data / "browsers" / id, chromium=self.config.chromium,
            allow=self.config.allow_addresses, block=frozenset({self.config.public_host}),  # the hub's own app stays out of reach
        )

    def add_browser(self, name: str, url: str | None) -> Slot:
        if len(self.store["browsers"]) >= self.config.max_browsers:
            raise Refused(f"There can be {self.config.max_browsers} cloud browsers. Remove one first.")
        id = "browser-" + secrets.token_hex(3)
        name = clean_name(name) or "Cloud browser"
        self.store["browsers"][id] = {"name": name, "url": url}
        self.store.save()
        self.event(id, "you", f"Added {name}")
        return self.add_screen(self._browser(id, name, url))

    async def remove(self, screen: str) -> None:
        slot = self.slot(screen)
        self.stop(screen, "you", quiet=True)
        del self.slots[screen]
        self._save_stops()
        was_browser = self.store["browsers"].pop(screen, None)
        for key, saved in list(self.store["hosts"].items()):
            if saved["id"] == screen:
                del self.store["hosts"][key]
        self.store.save()
        if slot.streamer:
            slot.streamer.cancel()
        with contextlib.suppress(Exception):
            await slot.screen.close()
        if was_browser:  # its cookies and logins go too
            await asyncio.to_thread(shutil.rmtree, self.config.data / "browsers" / screen, ignore_errors=True)
        self.event(None, "you", f"Removed {slot.screen.name}")
        self.changed()

    # --- computers that dial in ---

    def pair(self, kind: str, name: str) -> dict:
        if kind not in ("desktop", "iphone"):
            raise Refused("Only a computer or an iPhone can be paired.")
        now = time.time()
        self._pairs = {key: pair for key, pair in list(self._pairs.items())[-20:] if pair["expires"] > now}
        code = "".join(secrets.choice(_ALPHABET) for _ in range(8))
        name = clean_name(name) or ("iPhone" if kind == "iphone" else "Computer")
        self._pairs[hashed(code)] = {"kind": kind, "name": name, "expires": now + PAIR_SECONDS}
        return {
            "code": code, "expires_in": PAIR_SECONDS,
            "command": f"python -m skydive.host --hub {self.config.public_url} --pair {code} --screen {kind}",
        }

    def welcome(self, hello: dict) -> tuple[RemoteScreen, str | None] | None:
        """The screen for a computer that said hello, and a new token when it came with a pairing code."""
        code, token = str(hello.get("code") or "").strip().upper(), str(hello.get("token") or "")
        if token and (saved := self.store["hosts"].get(hashed(token))):
            slot = self.slots.get(saved["id"])
            return (slot.screen, None) if slot else None
        pair = self._pairs.get(hashed(code)) if code else None
        if not pair or pair["expires"] < time.time() or pair["kind"] != hello.get("kind"):
            return None
        del self._pairs[hashed(code)]  # a code works once
        token = secrets.token_urlsafe(32)
        id = f"{pair['kind']}-{secrets.token_hex(3)}"
        self.store["hosts"][hashed(token)] = {"id": id, "name": pair["name"], "kind": pair["kind"]}
        self.store.save()
        slot = self.add_screen(RemoteScreen(id, pair["name"], pair["kind"]))
        self.event(id, "hub", f"{pair['name']} is paired")
        return slot.screen, token

    # --- look ---

    async def look(self, slot: Slot, max_age: float = 0) -> Frame:
        async with slot.lock:
            return await self._look(slot, max_age)

    async def _look(self, slot: Slot, max_age: float = 0) -> Frame:
        start = time.monotonic()
        if slot.frame and start - slot.looked < max_age:
            return slot.frame
        frame = await slot.screen.look()
        slot.looked = time.monotonic()
        slot.look_time = slot.looked - start
        old = slot.frame
        if old is None or old.jpeg != frame.jpeg or old.elements != frame.elements:
            slot.frame = frame
            for gui in self.guis:
                gui.new_frame(slot)
            if old is None or (old.width, old.height) != (frame.width, frame.height):
                self.changed()
        return slot.frame

    def stream(self, slot: Slot) -> None:
        """Keep looking while a web app watches this screen."""
        if slot.streamer is None or slot.streamer.done():
            slot.streamer = asyncio.create_task(self._stream(slot))

    async def _stream(self, slot: Slot) -> None:
        while any(gui.watching == slot.id for gui in self.guis):
            pause = min(4, max(0.6, slot.look_time * 2))
            try:
                await self.look(slot, max_age=pause * 0.8)
            except ScreenError:
                pause = 3
            except Exception:
                log.warning("Looking at %s failed", slot.id, exc_info=True)
                pause = 5
            await asyncio.sleep(pause)

    # --- jobs and Stop ---

    async def job(self, slot: Slot, work, alone: bool = True):
        """Run work on a screen so that Stop can cancel it. Raises Stopped when that happens."""
        if alone and slot.jobs:
            work.close()
            raise Busy("This screen is busy with another job. Wait for it, or stop it.")
        task = asyncio.ensure_future(work)
        slot.jobs.add(task)
        self.changed()
        try:
            return await task
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise  # the caller itself went away
            raise Stopped from None
        finally:
            slot.jobs.discard(task)
            self.changed()

    def stop(self, screen: str | None, who: str, quiet: bool = False) -> None:
        """Cancel what runs. When the owner stops, nothing starts again until the owner resumes."""
        slots = [self.slot(screen)] if screen else list(self.slots.values())
        if who == "you":
            if screen:
                slots[0].stopped = True
            else:
                self.stopped = True
            self._save_stops()
        for slot in slots:
            for task in slot.jobs:
                task.cancel()
            slot.unfinished = None
            if hasattr(slot.screen, "halt"):
                slot.screen.halt()
            for approval in self.approvals.values():
                if approval.screen == slot.id and approval.state == "waiting":
                    self._answer(approval, "denied", "Stopped.")
        if not quiet:
            self.event(screen, who, "Stop" if screen else "Stop everything")
        self.changed()

    def _save_stops(self) -> None:
        self.store["settings"].update(stopped=self.stopped, stopped_screens=[slot.id for slot in self.slots.values() if slot.stopped])
        self.store.save()

    def resume(self, screen: str | None) -> None:
        if screen:
            self.slot(screen).stopped = False
        else:
            self.stopped = False
            for slot in self.slots.values():
                slot.stopped = False
        self._save_stops()
        self.event(screen, "you", "Go on")
        self.changed()

    # --- the one door to a screen ---

    async def perform(self, slot: Slot, action: Action, who: str, *, seen: Frame | None = None, hint: str = "", agreed: Approval | None = None) -> Target:
        """Look, compare with what was seen, check the rules, and only then do it.

        Raises Stopped, Changed, NeedApproval or ScreenError. When it raises, nothing was done,
        except for a ScreenError from the screen itself.
        """
        async with slot.lock:
            if who != "you":
                self._may_act(slot, agreed)
            now = await self._look(slot)
            if seen is not None and (why := target_changed(seen, now, action)):
                raise Changed(why)
            target = await self._target(slot, now, action)
            if agreed and target.label != agreed.label:
                raise Changed("Something else is at that place now.")
            if who != "you" and not agreed:
                verdict = check(action, target, mode=self.mode, hint=hint)
                if verdict.ask:
                    agreed = self._yes_from_before(slot, action, now, target)
                    if agreed is None:
                        raise NeedApproval(self._ask(slot, action, now, target, verdict.why, who))
                    agreed.done, agreed.note = True, "The hub did it."
            if who != "you":
                self._may_act(slot, agreed)  # Stop may have been pressed while we looked
            await self._do(slot, action, target, now, who, agreed)
            slot.last_target = target if action.x is not None else slot.last_target
            slot.looked = 0  # the old picture is out of date
        self.event(slot.id, who, describe(action, target))
        return target

    def _may_act(self, slot: Slot, agreed: Approval | None) -> None:
        if self.stopped or slot.stopped:
            raise Stopped
        if agreed:
            return
        for approval in self.approvals.values():
            # While a question is open, nobody but the owner moves a real device: the web app with the
            # Allow button could be on that very screen.
            if approval.state == "waiting" and (approval.screen == slot.id or slot.real):
                raise NeedApproval(approval)

    async def _target(self, slot: Slot, now: Frame, action: Action) -> Target:
        """What the action would hit, as exactly as this screen can say it."""
        if action.action in ("scroll", "wait", "open"):
            return Target()
        probe = getattr(slot.screen, "probe", None)
        found = await probe(action) if probe else None
        if found and found.readable:
            return found
        x, y = (action.x2, action.y2) if action.action == "drag" else (action.x, action.y)
        around = " . ".join(e.label for e in now.elements)[:600]
        if x is None:
            # The last field that was tapped, if it is still on the screen.
            last = slot.last_target
            still = last and is_text_field(last.role) and any((e.label, e.role) == (last.label, last.role) for e in now.elements)
            return (last if still else None) or found or Target(context=around, readable=False)
        hit = element_at(now.elements, x, y)
        if hit:
            return Target(hit.label, hit.role, hit.secret, around)
        return Target(context=(found.context if found else "") or around, readable=False)

    async def _do(self, slot: Slot, action: Action, target: Target, now: Frame, who: str, agreed: Approval | None) -> None:
        moves_real = slot.real and who != "you"
        self._real_steps += moves_real
        try:
            run = getattr(slot.screen, "do_approved", slot.screen.do) if agreed or who == "you" else slot.screen.do
            await run(action)
        except AskOwner as wish:
            raise NeedApproval(self._ask(slot, action, now, target, str(wish), who)) from None
        finally:
            if moves_real:
                self._real_steps -= 1
                self._real_step_end = time.monotonic()

    def owner_check(self) -> None:
        """Refuse a tap in the web app that may have come from Claude's own hand on the same phone or computer."""
        if self._real_steps or time.monotonic() - self._real_step_end < OWN_TAP_SECONDS:
            raise Refused("Claude is moving on a real screen right now. Wait 3 seconds and try again.")

    # --- approvals ---

    def _ask(self, slot: Slot, action: Action, frame: Frame, target: Target, why: str, who: str) -> Approval:
        approval = Approval(
            id=secrets.token_hex(6), screen=slot.id, text=f"{describe(action, target)}. {why}", action=action,
            frame=slot.give(frame), label=target.label, who=who, ts=time.time(),
        )
        self.approvals[approval.id] = approval
        for old in [a.id for a in self.approvals.values() if a.state != "waiting"][:-50]:
            del self.approvals[old]
        self.event(slot.id, "hub", f"Asks you: {approval.text}")
        for gui in self.guis:
            gui.tell({"type": "approval", "approval": approval.public()})
        self.changed()
        return approval

    def _yes_from_before(self, slot: Slot, action: Action, now: Frame, target: Target) -> Approval | None:
        """A yes that could not be used at once, because the owner had to leave the app on the phone to give it.

        It counts once, for the same step at the same place, while that place looks the same.
        """
        for old in self.approvals.values():
            same = (old.action.action, old.action.text, old.label) == (action.action, action.text, target.label)
            if old.state == "allowed" and not old.done and old.answered.is_set() and old.screen == slot.id and same:
                near = all(abs((a or 0) - (b or 0)) <= 15 for a, b in ((old.action.x, action.x), (old.action.y, action.y), (old.action.x2, action.x2), (old.action.y2, action.y2)))
                if near and time.time() - old.ts < APPROVAL_SECONDS / 2 and target_changed(old.frame, now, action) is None:
                    return old
        return None

    def _answer(self, approval: Approval, state: str, note: str = "", done: bool = False) -> None:
        approval.state, approval.note, approval.done = state, note, done
        approval.answered.set()
        self.changed()

    async def resolve(self, id: str, allow: bool) -> Approval:
        """The owner's answer. When it is yes, the hub does the step itself, once, right now."""
        approval = self.approvals.get(id)
        if approval is None or approval.state != "waiting":
            raise Refused("This question is no longer open.")
        if not allow:
            self.event(approval.screen, "you", "Said no")
            self._answer(approval, "denied", "The owner said no.")
            return approval
        approval.state = "allowed"  # from here on a second answer is refused
        self.event(approval.screen, "you", "Said yes")
        note, done = "", False
        try:
            slot = self.slot(approval.screen)
            await self.job(slot, self.perform(slot, approval.action, approval.who, seen=approval.frame, agreed=approval), alone=False)
            note, done = "The hub did it.", True
        except Stopped:
            note, approval.ts = "Stopped before it was done.", 0  # this yes is used up
        except Changed as change:
            note = f"Not done yet. {change.why} The yes still counts once for the same step: bring that place back and do it again."
        except NeedApproval:
            note = "Not done. The screen asked again."
        except ScreenError as error:
            note = f"Not done. {error}"
        finally:
            self._answer(approval, "allowed", note or "Not done.", done)
        if not done:
            self.event(approval.screen, "hub", note)
        return approval


def clean_name(name: str) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in str(name or "")).split())[:40]


__all__ = ["Approval", "Busy", "Changed", "Hub", "NeedApproval", "OFFLINE", "Refused", "Slot", "Stopped", "Verdict", "clean_name"]
