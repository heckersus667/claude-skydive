"""The fly loop, exact actions, approvals and Stop, on a practice screen."""
import asyncio
import json
import time

import pytest

from helpers import middle, tap
from skydive.hub.core import Hub, Refused, Stopped
from skydive.hub.flight import act, fly
from skydive.hub.store import Store
from skydive.safety import Target
from skydive.screens.fake import FakeScreen
from skydive.types import Action, PilotStep


async def seen(hub, slot):
    return slot.give(await hub.look(slot))


async def test_the_pilot_does_the_steps(hub, slot, screen, pilot):
    pilot.script = {"Tap Settings": [tap("Settings")], "Tap Home": [tap("Home")]}
    report = await fly(hub, slot, ["Tap Settings", "Tap Home"], "claude")
    assert report.status == "done" and report.steps_left == []
    assert report.did == ['Tap "Settings"', 'Tap "Home"']
    assert len(screen.done) == 2 and screen.page == "Home" and report.frame.id in slot.given


async def test_a_plain_next_button_beside_a_risky_one_asks(hub, slot, screen):
    screen.page = "Settings"
    frame = await seen(hub, slot)
    assert (await act(hub, slot, Action("tap", *middle(frame, "Next")), frame.id)).status == "need_approval"


@pytest.mark.parametrize("answer, words", [
    (PilotStep(Action("tap", 500, 140), 0.2), "not sure"),
    (PilotStep(Action("ask", text="Which of the two?"), 0.0), "Which of the two?"),
    (PilotStep(Action("tap"), 0.9), "does not work"),
])
async def test_the_pilot_asks_claude_when_unsure(hub, slot, screen, pilot, answer, words):
    pilot.script = {"Tap Next": [answer]}
    report = await fly(hub, slot, ["Tap Next", "Tap Home"], "claude")
    assert report.status == "need_claude" and words in report.question
    assert report.steps_left == ["Tap Next", "Tap Home"] and report.frame
    assert screen.done == []


async def test_a_pilot_that_breaks_does_not_break_the_hub(hub, slot, pilot):
    def broken(frame):
        raise RuntimeError("prompt with hunter2")
    pilot.script = {"Tap Next": [broken]}
    report = await fly(hub, slot, ["Tap Next"], "claude")
    assert report.status == "need_claude" and "hunter2" not in json.dumps(list(hub.events)) + report.question


async def test_nothing_changes_twice_means_ask_claude(hub, slot, screen, pilot):
    screen.pages["Home"].append(("button", "Dead"))
    screen.pages["Home"].append(("button", "Dead too"))
    pilot.script = {"Tap it": [tap("Dead"), tap("Dead too"), tap("Dead")]}
    report = await fly(hub, slot, ["Tap it"], "claude")
    assert report.status == "need_claude" and "Nothing changes" in report.question
    assert len(screen.done) == 2


async def test_a_long_job_comes_back_in_time_and_goes_on(hub, slot, pilot, screen):
    hub.config.fly_seconds = 2.5

    async def slow():
        await asyncio.sleep(5)
    pilot.script = {"Tap Settings": [tap("Settings")], "Slow": [lambda frame: slow()]}
    start = time.monotonic()
    report = await fly(hub, slot, ["Tap Settings", "Slow"], "claude")
    assert time.monotonic() - start < 4
    assert report.status == "need_claude" and report.steps_left == ["Slow"] and "again" in report.question


async def test_a_step_goes_on_where_it_stopped(hub, slot, pilot, screen):
    pilot.script = {"Search for shoes": [tap("Search"), Action("type", text="shoes")]}
    slot.unfinished = ("Search for shoes", [Action("tap", 500, 260)])
    slot.last_target = Target("Search", "searchbox")
    screen._focus = "Search"
    report = await fly(hub, slot, ["Search for shoes"], "claude")
    assert report.status == "done" and screen.typed == {"Search": "shoes"} and len(screen.done) == 1


# --- approvals ---


async def test_buying_waits_for_the_owner_and_the_hub_does_it_once(hub, slot, screen, pilot):
    screen.pages["Buy now"] = [("button", "Home")]
    pilot.script = {"Tap Buy now": [tap("Buy now")]}
    report = await fly(hub, slot, ["Tap Buy now"], "claude")
    assert report.status == "need_approval" and screen.done == [] and report.steps_left == ["Tap Buy now"]
    assert "Buy now" in report.note
    answer = await hub.resolve(report.approval_id, True)
    assert answer.done and answer.state == "allowed" and len(screen.done) == 1
    with pytest.raises(Refused):
        await hub.resolve(report.approval_id, True)
    assert len(screen.done) == 1


async def test_an_answer_while_the_call_waits(hub, slot, screen, pilot):
    hub.config.approval_wait = 5
    screen.pages["Buy now"] = [("button", "Home")]
    frame = await seen(hub, slot)
    call = asyncio.create_task(act(hub, slot, Action("tap", *middle(frame, "Buy now")), frame.id))
    while not hub.approvals:
        await asyncio.sleep(0.01)
    await hub.resolve(next(iter(hub.approvals)), True)
    report = await call
    assert report.status == "done" and screen.page == "Buy now" and len(screen.done) == 1


async def test_no_means_no(hub, slot, screen):
    frame = await seen(hub, slot)
    report = await act(hub, slot, Action("tap", *middle(frame, "Buy now")), frame.id)
    await hub.resolve(report.approval_id, False)
    assert screen.done == [] and hub.approvals[report.approval_id].state == "denied"


async def test_a_yes_does_not_count_for_a_changed_screen(hub, slot, screen):
    screen.page = "Settings"
    frame = await seen(hub, slot)
    report = await act(hub, slot, Action("tap", *middle(frame, "Delete account")), frame.id)
    screen.pages["Settings"][1] = ("button", "Delete everything")
    answer = await hub.resolve(report.approval_id, True)
    assert screen.done == [] and not answer.done and "Not done" in answer.note


async def test_a_yes_counts_once_when_the_screen_comes_back(hub, slot, screen):
    """On the owner's own phone, saying yes means leaving the app that Claude works in."""
    frame = await seen(hub, slot)
    action = Action("tap", *middle(frame, "Buy now"))
    report = await act(hub, slot, action, frame.id)
    screen.page = "Settings"
    assert not (await hub.resolve(report.approval_id, True)).done
    screen.page = "Home"
    frame = await seen(hub, slot)
    assert (await act(hub, slot, action, frame.id)).status == "done" and len(screen.done) == 1
    frame = await seen(hub, slot)
    assert (await act(hub, slot, action, frame.id)).status == "need_approval" and len(screen.done) == 1


async def test_secrets_ask_in_auto_mode_and_never_show_up(hub, slot, screen):
    hub.set_mode("auto")
    frame = await seen(hub, slot)
    x, y = middle(frame, "Password")
    report = await act(hub, slot, Action("type", x, y, text="hunter2hunter2"), frame.id)
    assert report.status == "need_approval"
    shown = json.dumps([hub.state(), list(hub.events), report.note])
    assert "hunter2" not in shown and "14 characters" in shown
    await hub.resolve(report.approval_id, True)
    assert screen.typed == {"Password": "hunter2hunter2"}
    assert "hunter2" not in json.dumps([hub.state(), list(hub.events)])


async def test_an_open_question_blocks_claude_on_every_real_device(hub, slot, screen, pilot):
    phone = FakeScreen(id="phone", kind="iphone")
    other = hub.add_screen(phone)
    frame = await seen(hub, slot)
    asked = await act(hub, slot, Action("tap", *middle(frame, "Buy now")), frame.id)
    frame = await seen(hub, other)
    report = await act(hub, other, Action("tap", *middle(frame, "Settings")), frame.id)
    assert report.status == "need_approval" and report.approval_id == asked.approval_id and phone.done == []


async def test_a_tap_right_after_claude_moved_a_real_device_is_not_the_owners(hub, screen):
    phone = FakeScreen(id="phone", kind="iphone")
    other = hub.add_screen(phone)
    frame = await seen(hub, other)
    assert (await act(hub, other, Action("tap", *middle(frame, "Settings")), frame.id)).status == "done"
    hub._real_step_end = time.monotonic()
    with pytest.raises(Refused):
        hub.owner_check()
    hub._real_step_end = time.monotonic() - 10
    hub.owner_check()


async def test_questions_run_out(hub, slot, screen):
    frame = await seen(hub, slot)
    report = await act(hub, slot, Action("tap", *middle(frame, "Buy now")), frame.id)
    hub.approvals[report.approval_id].ts -= 700
    ticker = asyncio.create_task(hub._tick())
    await asyncio.wait_for(hub.approvals[report.approval_id].answered.wait(), 2)
    ticker.cancel()
    assert hub.approvals[report.approval_id].state == "denied"


# --- one exact action ---


async def test_act_refuses_when_the_place_has_changed(hub, slot, screen):
    frame = await seen(hub, slot)
    screen.page = "Settings"
    report = await act(hub, slot, Action("tap", *middle(frame, "Settings")), frame.id)
    assert report.status == "changed" and screen.done == []
    assert report.frame.id != frame.id and report.frame.id in slot.given


async def test_act_goes_on_when_only_another_place_changed(hub, slot, screen):
    frame = await seen(hub, slot)
    screen.typed["Password"] = "12345678"
    assert (await act(hub, slot, Action("tap", *middle(frame, "Settings")), frame.id)).status == "done"


async def test_act_refuses_a_frame_it_never_gave_out(hub, slot, screen):
    report = await act(hub, slot, Action("tap", 500, 140), "made-up")
    assert report.status == "changed" and screen.done == [] and report.frame


# --- Stop ---


async def test_stop_cancels_at_once_and_stays(hub, slot, screen, pilot):
    screen.slow = 30
    pilot.script = {"Tap Settings": [tap("Settings")]}
    call = asyncio.create_task(fly(hub, slot, ["Tap Settings", "Tap Next"], "claude"))
    while not slot.lock.locked() or not pilot.calls:
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.1)
    start = time.monotonic()
    hub.stop(None, "you")
    screen.slow = 0
    report = await asyncio.wait_for(call, 3)
    assert report.status == "stopped" and time.monotonic() - start < 1 and screen.done == []
    frame = await seen(hub, slot)
    assert (await act(hub, slot, Action("tap", 500, 140), frame.id)).status == "stopped"
    assert (await fly(hub, slot, ["Tap Settings"], "claude")).status == "stopped" and screen.done == []
    hub.resume(None)
    assert (await act(hub, slot, Action("tap", 500, 140), frame.id)).status == "done"


async def test_stop_also_holds_after_a_restart(hub, config, screen, pilot):
    hub.stop("fake", "you")
    again = Hub(config, Store(config.data), pilot)
    assert again.add_screen(FakeScreen()).stopped and not again.stopped
    hub.stop(None, "you")
    assert Hub(config, Store(config.data), pilot).stopped
    hub.resume(None)
    fresh = Hub(config, Store(config.data), pilot)
    assert not fresh.stopped and not fresh.add_screen(FakeScreen()).stopped


async def test_stop_for_one_screen_only(hub, slot, screen):
    other = hub.add_screen(FakeScreen(id="two"))
    hub.stop("fake", "you")
    frame = await seen(hub, other)
    assert (await act(hub, other, Action("tap", 500, 140), frame.id)).status == "done"
    with pytest.raises(Stopped):
        await hub.perform(slot, Action("tap", 500, 140), "claude")


async def test_stop_takes_back_an_open_question(hub, slot, screen):
    frame = await seen(hub, slot)
    report = await act(hub, slot, Action("tap", *middle(frame, "Buy now")), frame.id)
    hub.stop("fake", "you")
    with pytest.raises(Refused):
        await hub.resolve(report.approval_id, True)
    assert screen.done == []


async def test_claude_can_stop_but_not_lock_the_screen(hub, slot, screen):
    hub.stop("fake", "claude")
    frame = await seen(hub, slot)
    assert (await act(hub, slot, Action("tap", 500, 140), frame.id)).status == "done"


async def test_the_owner_may_tap_without_a_question_even_while_stopped(hub, slot, screen):
    hub.stop(None, "you")
    frame = await hub.look(slot)
    await hub.perform(slot, Action("tap", *middle(frame, "Buy now")), "you")
    assert len(screen.done) == 1 and not hub.approvals


async def test_two_jobs_do_not_mix(hub, slot, screen, pilot):
    screen.slow = 0.5
    pilot.script = {"Tap Settings": [tap("Settings")]}
    first = asyncio.create_task(fly(hub, slot, ["Tap Settings"], "claude"))
    await asyncio.sleep(0.2)
    second = await fly(hub, slot, ["Tap Settings"], "claude")
    assert second.status == "need_claude" and "busy" in second.question
    assert (await first).status == "done"
