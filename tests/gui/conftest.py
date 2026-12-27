"""Starts the pretend hub from phone/demo and a Chromium that behaves like an iPhone.

The pretend hub follows the HTTP and WebSocket contract, so the page is tested against the same answers.
Run: python3 -m pytest tests/gui      (needs playwright; CHROMIUM=/path/to/chromium if it is not found)
Pictures land in the folder named by SKYDIVE_SHOTS, if it is set.
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "phone"))

from demo.hub import DemoHub  # noqa: E402
from demo.state import Demo  # noqa: E402

from devices import IPHONE  # noqa: E402


@pytest.fixture
def hub():
    server = DemoHub(ROOT / "skydive" / "gui", demo=Demo(step_seconds=0.15, pair_seconds=0.8), password="right horse")
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="session")
def chromium():
    api = pytest.importorskip("playwright.sync_api")
    path = os.environ.get("CHROMIUM") or next((p for p in ("/opt/pw-browsers/chromium",) if os.path.exists(p)), None)
    with api.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=path)
        yield browser
        browser.close()


@pytest.fixture
def phone(chromium, hub):
    """phone(...) opens the page like an iPhone does. Errors in the page fail the test."""
    contexts, problems = [], []
    expected = ("Failed to load resource", "WebSocket", "ERR_")   # tests that cut the connection cause these

    def open_page(*, size=IPHONE, dark=False, language="en-US", login=True, touch=True, setup=None, **options):
        context = chromium.new_context(
            viewport=size, device_scale_factor=2, is_mobile=touch, has_touch=touch, locale=language,
            color_scheme="dark" if dark else "light", **options)
        contexts.append(context)
        page = context.new_page()
        page.set_default_timeout(6000)
        page.on("pageerror", lambda error: problems.append(str(error)))
        page.on("console", lambda m: problems.append(m.text)
                if m.type == "error" and not any(word in m.text for word in expected) else None)
        if setup:
            context.add_init_script(setup)
        page.goto(hub.url)
        if login:
            page.fill("#password", hub.password)
            page.click("#login button")
            page.wait_for_selector(".stage-box:not(.empty)")
        return page

    yield open_page
    for context in contexts:
        context.close()
    assert problems == []


@pytest.fixture
def shot():
    folder = os.environ.get("SKYDIVE_SHOTS")

    def save(page, name):
        if folder:
            Path(folder).mkdir(parents=True, exist_ok=True)
            page.wait_for_timeout(450)   # sheets have finished moving
            page.screenshot(path=Path(folder) / f"{name}.png")

    return save
