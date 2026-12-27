"""The computer driver on a real X screen, and the iPhone wrapper against a stand-in program."""
import asyncio
import gc
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from helpers import CHROMIUM, middle
from skydive.hub.flight import act
from skydive.screens import AskOwner, ScreenError
from skydive.screens.iphone import IPhoneScreen
from skydive.types import Action

HERE = Path(__file__).parent


# --- iPhone, with a stand-in for the agent-iphone program ---


@pytest.fixture
def phone(tmp_path, monkeypatch):
    monkeypatch.setenv("SKYDIVE_STAND_IN", str(tmp_path))
    program = tmp_path / "agent-iphone"
    program.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{HERE / "phone_stand_in.py"}" "$@"\n')
    program.chmod(0o755)
    screen = IPhoneScreen(command=str(program))
    screen.calls = lambda: [json.loads(line) for line in (tmp_path / "calls.jsonl").read_text().splitlines()]
    screen.mode = lambda name: (tmp_path / "mode").write_text(name)
    return screen


async def test_phone_look(phone):
    frame = await phone.look()
    assert (frame.width, frame.height) == (590, 1278) and frame.jpeg[:2] == b"\xff\xd8"
    assert [(e.label, e.box, e.secret) for e in frame.elements] == [("Send", (800, 900, 900, 950), False), ("Message", (100, 900, 700, 950), False), ("Passcode", (100, 200, 900, 250), True)]
    assert (await phone.probe(Action("tap", 850, 920))).label == "Send"
    assert (await phone.probe(Action("type", text="x"))).label == "Message"
    assert not (await phone.probe(Action("tap", 500, 20))).readable


async def test_phone_steps(phone):
    await phone.do(Action("type", 400, 920, text="geheimer Text 😀"))
    await phone.do(Action("scroll", dy=500))
    await phone.do(Action("key", text="home"))
    await phone.do(Action("open", text="Notes"))
    await phone.do(Action("open", text="example.com"))
    calls = phone.calls()
    assert not any("geheimer" in " ".join(c["arguments"]) for c in calls)  # not in the process list
    assert calls[0]["data"] == [{"action": "tap", "x": 0.4, "y": 0.92, "coord_space": "normalized"}, {"action": "sleep", "seconds": 0.5}, {"action": "type_text", "text": "geheimer Text 😀"}]
    swipe = calls[1]["data"][0]
    assert swipe["action"] == "swipe" and swipe["y"] == 0.75 and swipe["y2"] == 0.25
    assert calls[2]["data"] == [{"action": "home"}]
    assert calls[4]["data"] == [{"action": "launch_app", "bundle_id": "com.example.notes"}]
    assert calls[5]["data"] == [{"action": "open_url", "uri": "https://example.com"}]


async def test_phone_problems_are_plain_and_hide_typed_text(phone):
    phone.mode("locked")
    with pytest.raises(ScreenError, match="locked") as error:
        await phone.do(Action("type", text="hunter2"))
    assert "hunter2" not in str(error.value)
    with pytest.raises(ScreenError, match="not installed"):
        await IPhoneScreen(command="no-such-program").look()


async def test_what_agent_iphone_calls_risky_goes_to_the_owner(phone, hub):
    phone.mode("risky")
    with pytest.raises(AskOwner):
        await phone.do(Action("tap", 400, 920))
    slot = hub.add_screen(phone)
    frame = slot.give(await hub.look(slot))
    report = await act(hub, slot, Action("tap", 400, 920), frame.id)
    assert report.status == "need_approval"
    assert (await hub.resolve(report.approval_id, True)).done
    assert phone.calls()[-1]["data"][0]["confirm_risky"] is True


async def test_stop_ends_the_program(phone):
    phone.mode("slow")
    job = asyncio.create_task(phone.do(Action("tap", 1, 1)))
    await asyncio.sleep(0.5)
    start = time.monotonic()
    phone.halt()
    with pytest.raises(ScreenError):
        await job
    assert time.monotonic() - start < 2


# --- a Linux desktop ---


@pytest.fixture(scope="module")
def display():
    if not shutil.which("Xvfb") or not Path(CHROMIUM).exists():
        pytest.skip("needs Xvfb and Chromium")
    reader, writer = os.pipe()
    server = subprocess.Popen(["Xvfb", "-displayfd", str(writer), "-screen", "0", "1280x900x24"], pass_fds=[writer], stderr=subprocess.DEVNULL)
    number = os.read(reader, 20).decode().strip()
    before = os.environ.get("DISPLAY")
    os.environ["DISPLAY"] = f":{number}"
    yield f":{number}"
    gc.collect()  # lets go of the display before it ends
    server.terminate()
    server.wait()
    os.environ.pop("DISPLAY") if before is None else os.environ.update(DISPLAY=before)


async def test_a_real_desktop(display, hub):
    """A normal Chromium window on an X screen, driven only by mouse and keyboard."""
    pytest.importorskip("pynput")
    from playwright.async_api import async_playwright

    from skydive.screens.desktop import DesktopScreen

    screen = DesktopScreen()
    async with async_playwright() as playwright:
        app = await playwright.chromium.launch(executable_path=CHROMIUM, headless=False, args=["--window-size=1280,900", "--window-position=0,0"], env={**os.environ, "DISPLAY": display})
        page = await app.new_page(no_viewport=True)
        await page.goto((HERE / "pages" / "shop.html").as_uri())
        await page.wait_for_timeout(500)

        async def place(selector: str) -> tuple[int, int]:
            spot = await page.evaluate("""(s) => { const b = document.querySelector(s).getBoundingClientRect();
                return [window.screenX + (window.outerWidth - window.innerWidth) / 2 + b.x + b.width / 2, window.screenY + window.outerHeight - window.innerHeight + b.y + b.height / 2]; }""", selector)
            return round(spot[0] * 1000 / 1280), round(spot[1] * 1000 / 900)

        async def note() -> str:
            await page.wait_for_timeout(150)
            return await page.evaluate("document.getElementById('note').textContent")

        frame = await screen.look()
        assert (frame.width, frame.height) == (1280, 900) and frame.elements == ()
        await screen.do(Action("tap", *await place("#more")))
        assert await note() == "more shown"
        text = "Käse GRÖSSE ß € é 😀 你好"
        await screen.do(Action("type", *await place("#q"), text=text))
        await page.wait_for_timeout(300)
        assert await page.evaluate("document.getElementById('q').value") == text
        await screen.do(Action("key", text="ctrl+a"))
        await screen.do(Action("type", text="new"))
        await screen.do(Action("key", text="enter"))
        assert await note() == "searched: new"

        # This screen names no controls, so the hub asks before every tap, in both modes.
        slot = hub.add_screen(screen)
        hub.set_mode("auto")
        frame = slot.give(await hub.look(slot))
        report = await act(hub, slot, Action("tap", *await place("#buy")), frame.id)
        assert report.status == "need_approval" and await note() == "searched: new"
        assert (await hub.resolve(report.approval_id, True)).done and await note() == "BOUGHT"

        # Stop ends typing in the middle.
        long = "x" * 2000
        job = asyncio.create_task(screen.do(Action("type", *await place("#q"), text=long)))
        await asyncio.sleep(0.6)
        screen.halt()
        with pytest.raises(ScreenError):
            await asyncio.wait_for(job, 1)
        assert 0 < await page.evaluate("document.getElementById('q').value.length") < 2000
        await app.close()
    await screen.close()


async def test_a_desktop_opens_no_command_lines(monkeypatch):
    from skydive.screens.desktop import DesktopScreen

    screen = DesktopScreen()
    monkeypatch.setattr(screen, "_setup", lambda: None)
    for text in ("/bin/sh", "calc; rm -rf x", "../evil", "notes && x", "file:///etc/passwd", "a" * 80):
        with pytest.raises(ScreenError):
            await screen.do(Action("open", text=text))
    await screen.close()
