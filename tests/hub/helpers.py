"""Shared pieces for the hub tests: a real server on a free port, a stand-in pilot and a practice screen."""
from __future__ import annotations

import asyncio
import contextlib
import os
import socket
from pathlib import Path

import httpx
import pytest
import uvicorn

from skydive.hub.app import make_app
from skydive.hub.config import Config
from skydive.hub.core import Hub
from skydive.hub.store import Store
from skydive.screens.fake import FakeScreen
from skydive.types import Action, PilotStep

PASSWORD = "a long test password"
CHROMIUM = os.environ.get("SKYDIVE_CHROMIUM", "/opt/pw-browsers/chromium")


class ScriptPilot:
    """Stand-in pilot. Every step has a list of answers; after them it says done."""
    name = "script"

    def __init__(self, script: dict[str, list] | None = None):
        self.script = script or {}
        self.calls = 0

    async def ready(self) -> bool:
        return True

    async def next_action(self, *, instruction, frame, history):
        self.calls += 1
        answers = self.script.get(instruction, [])
        answer = answers[len(history)] if len(history) < len(answers) else Action("done")
        if callable(answer):
            answer = answer(frame)
        if asyncio.iscoroutine(answer):
            answer = await answer
        return answer if isinstance(answer, PilotStep) else PilotStep(answer, 0.9)


def middle(frame, label: str) -> tuple[int, int]:
    box = next(e.box for e in frame.elements if e.label == label)
    return (box[0] + box[2]) // 2, (box[1] + box[3]) // 2


def tap(label: str, sure: float = 0.9):
    return lambda frame: PilotStep(Action("tap", *middle(frame, label)), sure)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config(port=free_port(), password=PASSWORD, data=tmp_path, chromium=CHROMIUM, approval_wait=0.2, allow_loopback_apps=True)


@pytest.fixture
def pilot() -> ScriptPilot:
    return ScriptPilot()


@pytest.fixture
def hub(config, pilot) -> Hub:
    return Hub(config, Store(config.data), pilot)


@pytest.fixture
def screen(hub) -> FakeScreen:
    screen = FakeScreen()
    hub.add_screen(screen)
    return screen


@pytest.fixture
def slot(hub, screen):
    return hub.slot("fake")


@contextlib.asynccontextmanager
async def serving(config: Config, pilot, hub: Hub | None = None, model=None):
    """The whole app on a real port."""
    app = make_app(config, pilot, hub.store if hub else None, hub, model)
    server = uvicorn.Server(uvicorn.Config(app, host=config.host, port=config.port, log_level="warning", access_log=False, timeout_graceful_shutdown=2))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
        if task.done():
            await task
    try:
        yield app
    finally:
        server.should_exit = True
        await task


@pytest.fixture
async def app(config, pilot, hub):
    async with serving(config, pilot, hub) as app:
        yield app


@pytest.fixture
async def web(app, config):
    """The owner's web app, not logged in yet."""
    async with httpx.AsyncClient(base_url=config.public_url, timeout=30) as client:
        yield client


@pytest.fixture
async def owner(web):
    assert (await web.post("/api/login", json={"password": PASSWORD})).status_code == 200
    return web
