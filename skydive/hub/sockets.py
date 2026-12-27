"""The two WebSockets: /ws/gui for the owner's web app, /ws/host for computers that offer a screen."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging

from starlette.websockets import WebSocket, WebSocketDisconnect

from ..screens.wire import frame_header, pack, unpack
from .auth import Owner
from .core import Hub, Slot

log = logging.getLogger("skydive")
MAX_WORDS = 300


class Gui:
    """One open web app. Slow phones get every line of text, but only the newest picture."""

    def __init__(self, hub: Hub, socket: WebSocket):
        self._hub, self._socket = hub, socket
        self.watching: str | None = None
        self._words: list[dict] = []
        self._state = True
        self._slot: Slot | None = None
        self._sent: str | None = None
        self._wake = asyncio.Event()

    def tell(self, message: dict) -> None:
        self._words = [*self._words[-MAX_WORDS:], message]
        self._wake.set()

    def state_changed(self) -> None:
        self._state = True
        self._wake.set()

    def new_frame(self, slot: Slot) -> None:
        if slot.id == self.watching:
            self._slot = slot
            self._wake.set()

    def watch(self, screen: str | None) -> None:
        slot = self._hub.slots.get(screen) if isinstance(screen, str) else None
        self.watching, self._slot, self._sent = (slot.id if slot else None), slot, None
        if slot:
            self._hub.stream(slot)
        self._wake.set()

    async def send_all(self) -> None:
        while True:
            await self._wake.wait()
            self._wake.clear()
            if self._state:
                self._state = False
                await self._socket.send_text(json.dumps({"type": "state", "state": self._hub.state()}))
            words, self._words = self._words, []
            for message in words:
                await self._socket.send_text(json.dumps(message))
            slot, frame = self._slot, self._slot.frame if self._slot else None
            if frame and slot.id == self.watching and frame.id != self._sent:
                self._sent = frame.id
                await self._socket.send_bytes(pack(frame_header(slot.id, frame), frame.jpeg))


async def gui_socket(socket: WebSocket) -> None:
    hub: Hub = socket.app.state.hub
    owner: Owner = socket.app.state.owner
    if not owner.known(socket) or not socket.app.state.same_site(socket):
        await socket.close(4401)
        return
    await socket.accept()
    gui = Gui(hub, socket)
    for event in list(hub.events)[-50:]:
        gui.tell({"type": "event", "event": event})
    gui.state_changed()
    hub.guis.add(gui)
    sender = asyncio.create_task(gui.send_all())
    try:
        while True:
            message = json.loads(await socket.receive_text())
            if isinstance(message, dict) and message.get("type") == "watch":
                gui.watch(message.get("screen"))
    except (WebSocketDisconnect, ValueError, KeyError, RuntimeError):
        pass
    finally:
        hub.guis.discard(gui)
        sender.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await sender
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):  # already closed
            await socket.close()


async def host_socket(socket: WebSocket) -> None:
    hub: Hub = socket.app.state.hub
    owner: Owner = socket.app.state.owner
    visitor = owner.visitor(socket)
    await socket.accept()
    if owner.code_brake.blocked(visitor):
        await socket.close(4429, "too many tries")
        return
    try:
        hello = json.loads(await asyncio.wait_for(socket.receive_text(), 15))
        known = hub.welcome(hello) if isinstance(hello, dict) and hello.get("type") == "hello" else None
    except (WebSocketDisconnect, ValueError, KeyError, asyncio.TimeoutError):
        known = None
    if known is None:
        owner.code_brake.failed(visitor)
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):  # already closed
            await socket.close(4403, "wrong code or token")
        return
    screen, token = known
    writing = asyncio.Lock()

    async def send(text: str) -> None:
        async with writing:
            await socket.send_text(text)

    await send(json.dumps({"type": "paired", "screen": screen.id, **({"token": token} if token else {})}))
    screen.attach(send)
    hub.event(screen.id, "hub", f"{screen.name} is online")
    hub.changed()
    try:
        while True:
            message = await socket.receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("bytes"):
                header, jpeg = unpack(message["bytes"])
                screen.picture(header, jpeg)
            elif message.get("text"):
                answer = json.loads(message["text"])
                if isinstance(answer, dict) and answer.get("type") == "result":
                    screen.answer(answer)
    except (ValueError, KeyError, TypeError, RuntimeError):
        log.warning("The computer behind %s sent something wrong", screen.id)
    finally:
        # A newer connection of the same computer may have taken over already.
        if screen._send is send:
            screen.detach()
            hub.event(screen.id, "hub", f"{screen.name} is offline")
            hub.changed()
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):  # already closed
            await socket.close()
