"""Fly: the pilot carries out short plain steps, and hands back to Claude when it is not sure."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from ..safety import describe, is_text_field, public_step
from ..screens import ScreenError
from ..screens.images import calm
from ..screens.wire import BadAction, action_dict, action_from
from ..types import Action, Frame
from .core import Approval, Busy, Changed, Hub, NeedApproval, Slot, Stopped

MAX_STEPS = 8            # steps in one call
MAX_STEP_TEXT = 500
MAX_ACTIONS = 6          # actions for one step
MIN_CONFIDENCE = 0.5
VISIBLE = ("tap", "double_tap", "long_press", "right_click", "scroll", "drag", "open")


@dataclass
class Report:
    """What a call tells Claude."""
    status: str                          # done | need_claude | need_approval | stopped, and for act also changed | failed
    note: str = ""
    did: list[str] = field(default_factory=list)
    steps_left: list[str] = field(default_factory=list)
    question: str = ""
    idea: dict | None = None             # what the pilot would have done
    approval_id: str = ""
    frame: Frame | None = None


async def settle(hub: Hub, slot: Slot) -> Frame:
    """Wait until the screen holds still, at most 2 seconds."""
    await asyncio.sleep(0.25)
    before = await hub.look(slot)
    end = time.monotonic() + 2
    while time.monotonic() < end:
        await asyncio.sleep(0.2)
        after = await hub.look(slot)
        if await asyncio.to_thread(calm, before, after):
            return after
        before = after
    return before


async def _owner_answer(hub: Hub, approval: Approval, seconds: float) -> None:
    try:
        await asyncio.wait_for(approval.answered.wait(), max(0.0, min(hub.config.approval_wait, seconds)))
    except asyncio.TimeoutError:
        pass


def _waiting(approval: Approval) -> Report:
    return Report("need_approval", f"The owner has to decide in the Skydive app: {approval.text}", approval_id=approval.id)


# --- one exact action by Claude ---


async def act(hub: Hub, slot: Slot, action: Action, frame_id: str, who: str = "claude") -> Report:
    """One action, with a fresh picture back."""
    seen = slot.given.get(frame_id)
    if seen is None:
        return await _with_picture(hub, slot, Report("changed", "This frame_id is unknown or too old. Look at the new picture and decide again."))
    try:
        report = await hub.job(slot, _act(hub, slot, action, seen, who))
    except Stopped:
        report = Report("stopped", "The owner pressed Stop. Wait until the owner lets you go on.")
    except Busy as busy:
        report = Report("failed", str(busy))
    return await _with_picture(hub, slot, report)


async def _act(hub: Hub, slot: Slot, action: Action, seen: Frame, who: str) -> Report:
    try:
        target = await hub.perform(slot, action, who, seen=seen)
    except Changed as change:
        return Report("changed", f"Not done. {change.why} Look at the new picture and decide again.")
    except NeedApproval as need:
        await _owner_answer(hub, need.approval, hub.config.approval_wait)
        if need.approval.state == "waiting":
            return _waiting(need.approval)
        if need.approval.done and need.approval.action == action:
            await settle(hub, slot)
            return Report("done", "The owner allowed it and the hub did it.", did=[describe(action)])
        if need.approval.action != action:
            return Report("failed", "Another question to the owner was open, so this was not done. It is answered now. Look again and repeat this if it is still right.")
        return Report("failed", need.approval.note)
    except ScreenError as error:
        return Report("failed", str(error))
    await settle(hub, slot)
    return Report("done", did=[describe(action, target)])


async def _with_picture(hub: Hub, slot: Slot, report: Report) -> Report:
    if report.frame is None:
        try:
            report.frame = await hub.look(slot, max_age=0.5)
        except ScreenError as error:
            report.note = f"{report.note} {error}".strip()
    if report.frame:
        slot.give(report.frame)
    return report


# --- the pilot ---


async def fly(hub: Hub, slot: Slot, steps: list[str], who: str) -> Report:
    steps = [" ".join(step.split())[:MAX_STEP_TEXT] for step in steps if step.strip()][:20]
    if not steps:
        return await _with_picture(hub, slot, Report("need_claude", question="There are no steps. Give one to eight short plain steps."))
    if hub.stopped or slot.stopped:
        return await _with_picture(hub, slot, Report("stopped", "The owner pressed Stop. Wait until the owner lets you go on.", steps_left=steps))
    did: list[str] = []
    left = list(steps)
    try:
        report = await hub.job(slot, _fly(hub, slot, left, did, who))
    except Stopped:
        report = Report("stopped", "Stopped. Wait until the owner lets you go on.")
    except Busy as busy:
        report = Report("need_claude", question=str(busy))
    report.did, report.steps_left = did, left
    return await _with_picture(hub, slot, report)


async def _fly(hub: Hub, slot: Slot, left: list[str], did: list[str], who: str) -> Report:
    """Works through `left` and removes every finished step from it."""
    end = time.monotonic() + hub.config.fly_seconds
    hub.event(slot.id, who, f"Asked the pilot for {len(left)} step{'s' if len(left) > 1 else ''}")
    for _ in range(MAX_STEPS):
        if not left:
            break
        hub.event(slot.id, "pilot", f"Step: {public_step(left[0])}")
        try:
            report = await _step(hub, slot, left[0], did, end)
        except ScreenError as error:
            report = Report("need_claude", question=str(error))
        if report:
            if report.status == "need_claude":
                hub.event(slot.id, "pilot", "Asks Claude for help")
            return report
        slot.unfinished = None
        left.pop(0)
    if left:
        return Report("need_claude", question="That is enough for one call. Look at the picture, then call fly again with steps_left.")
    return Report("done")


async def _step(hub: Hub, slot: Slot, step: str, did: list[str], end: float) -> Report | None:
    """One step. None means it is finished."""

    def ask(question: str, idea: Action | None = None) -> Report:
        return Report("need_claude", question=question, idea=action_dict(idea) if idea else None)

    # Go on where the last call stopped when it is the same step.
    history = slot.unfinished[1] if slot.unfinished and slot.unfinished[0] == step else []
    slot.unfinished = (step, history)
    still = moved = 0
    for _ in range(MAX_ACTIONS):
        time_left = end - time.monotonic()
        if time_left < 2:
            return ask("The time for one call is over, and nothing is wrong. Call fly again with steps_left to go on.")
        frame = await hub.look(slot, max_age=0.3)
        try:
            idea = await asyncio.wait_for(hub.pilot.next_action(instruction=step, frame=frame, history=list(history)), time_left)
            # A model can answer anything, so its action is checked like one that comes from outside.
            action = idea.action if idea.action.action in ("ask", "done") else action_from(action_dict(idea.action))
            sure = idea.confidence >= MIN_CONFIDENCE    # also False for "not a number"
        except asyncio.TimeoutError:
            return ask("The pilot was too slow. Call fly again with steps_left, or use act for this step.")
        except BadAction as error:
            return ask(f"The pilot gave an action that does not work: {error}.")
        except Exception as error:
            # The class only: the message could hold the prompt with typed text.
            hub.event(slot.id, "hub", f"The pilot does not answer ({type(error).__name__})")
            return ask("The pilot does not answer. Use act to do this step yourself.")
        if action.action == "ask":
            return ask(action.text or "The pilot does not know how to go on.")
        if not sure:
            return ask(f"The pilot is not sure about this step ({idea.confidence:.0%}). Do it with act, or say it more exactly.", action)
        if action.action == "done":
            return None
        if len(history) >= 2 and action.action in ("tap", "type", "open") and history[-1] == history[-2] == action:
            return ask("The pilot wants to do the same thing for the third time.", action)

        try:
            target = await hub.perform(slot, action, "pilot", seen=frame, hint=step)
            did.append(describe(action, target))
        except Changed:
            moved += 1
            if moved >= 3:
                return ask("The screen keeps changing while the pilot works. Look at it and use act.", action)
            continue
        except NeedApproval as need:
            await _owner_answer(hub, need.approval, end - time.monotonic() - 1)
            if need.approval.state == "waiting":
                return _waiting(need.approval)
            if not need.approval.done:
                return ask(f"{need.approval.note} The step was: {need.approval.text}")
            if need.approval.screen != slot.id:
                continue  # it was about another screen
            target = None
            did.append(describe(action) + " (the owner allowed it)")
        history.append(action)
        after = await settle(hub, slot)
        quiet = target is not None and is_text_field(target.role)  # a tap into a field often shows nothing
        if action.action in VISIBLE and not quiet and await asyncio.to_thread(calm, frame, after):
            still += 1
            if still >= 2:
                return ask("Nothing changes on the screen after the pilot's actions.", action)
        else:
            still = 0
    return ask("This step took too many actions. Split it into smaller steps or use act.")
