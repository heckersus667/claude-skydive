"""A screen on another computer that dialed in to the hub (see skydive/host.py)."""
from __future__ import annotations

import asyncio
import itertools
import json
from typing import Awaitable, Callable

from ..safety import Target
from ..types import Action, Frame
from . import AskOwner, ScreenError
from .images import make_frame
from .wire import action_dict, element_from

OFFLINE = "This screen is offline. Start the Skydive host on that computer."


class RemoteScreen:
    def __init__(self, id: str, name: str, kind: str):
        self.id, self.name, self.kind = id, name, kind
        self._send: Callable[[str], Awaitable[None]] | None = None
        self._waiting: dict[int, asyncio.Future] = {}
        self._numbers = itertools.count(1)
        self._stops: set[asyncio.Task] = set()

    @property
    def online(self) -> bool:
        return self._send is not None

    # --- used by the /ws/host socket ---

    def attach(self, send: Callable[[str], Awaitable[None]]) -> None:
        self.detach()
        self._send = send

    def detach(self) -> None:
        self._send = None
        for waiting in self._waiting.values():
            if not waiting.done():
                waiting.set_exception(ScreenError(OFFLINE))
        self._waiting.clear()

    def answer(self, message: dict) -> None:
        """A {type: result} message."""
        waiting = self._waiting.pop(message.get("id"), None)
        if waiting is None or waiting.done():
            return
        if message.get("ok"):
            waiting.set_result(message)
        else:
            kind = AskOwner if message.get("ask_owner") else ScreenError
            waiting.set_exception(kind(str(message.get("error") or "The computer could not do it.")[:200]))

    def picture(self, header: dict, jpeg: bytes) -> None:
        waiting = self._waiting.pop(header.get("id"), None)
        if waiting is None or waiting.done():
            return
        try:
            elements = tuple(element_from(item) for item in (header.get("elements") or [])[:200])
            waiting.set_result(make_frame(jpeg, elements))
        except (ValueError, KeyError, TypeError, OSError):
            waiting.set_exception(ScreenError("The computer sent a picture that can not be read."))

    # --- Screen ---

    async def _ask(self, message: dict, seconds: float):
        if self._send is None:
            raise ScreenError(OFFLINE)
        number = next(self._numbers)
        waiting = self._waiting[number] = asyncio.get_running_loop().create_future()
        try:
            await self._send(json.dumps({**message, "id": number}))
            return await asyncio.wait_for(waiting, seconds)
        except asyncio.TimeoutError:
            raise ScreenError("The computer did not answer in time.") from None
        finally:
            self._waiting.pop(number, None)

    async def look(self) -> Frame:
        return await self._ask({"type": "look"}, 30)

    async def probe(self, action: Action) -> Target | None:
        # The words to type stay out of this message: only the place matters.
        bare = {**action_dict(action), **({"text": "\n" if "\n" in (action.text or "") else "a"} if action.action == "type" else {})}
        found = (await self._ask({"type": "probe", "action": bare}, 10)).get("target")
        if not isinstance(found, dict):
            return None
        return Target(
            str(found.get("label") or "")[:200], str(found.get("role") or "")[:40], bool(found.get("secret")),
            str(found.get("context") or "")[:600], bool(found.get("readable", True)),
        )

    async def do(self, action: Action) -> None:
        await self._ask({"type": "do", "action": action_dict(action)}, 40)

    async def do_approved(self, action: Action) -> None:
        await self._ask({"type": "do", "action": action_dict(action), "approved": True}, 40)

    def halt(self) -> None:
        if self._send:
            # Kept until it is sent: a task that nobody holds may vanish.
            task = asyncio.ensure_future(self._halt(self._send))
            self._stops.add(task)
            task.add_done_callback(self._stops.discard)

    @staticmethod
    async def _halt(send) -> None:
        try:
            await send(json.dumps({"type": "stop"}))
        except Exception:
            pass  # already offline

    async def close(self) -> None:
        self.halt()
