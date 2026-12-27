"""Offers this computer's screen, or an iPhone connected to it, to your hub.

    python -m skydive.host --hub https://your-hub --pair CODE --screen desktop

It only dials out, so nothing on this computer has to be opened to the internet. It can look, point, type,
scroll and open apps or web addresses. It has no command for files or a shell. Ctrl+C ends it.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import ipaddress
import json
import os
import platform
import random
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from .screens import AskOwner, ScreenError
from .screens.wire import BadAction, action_from, element_dict, frame_header, pack
from .types import Screen

SAVED = Path.home() / ".claude-skydive" / "host.json"
WRONG, SLOW_DOWN = 4403, 4429


class GiveUp(Exception):
    pass


def socket_url(hub: str) -> str:
    parts = urlsplit(hub if "://" in hub else "https://" + hub)
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or not host:
        raise GiveUp("The hub address must look like https://name.example.com")
    if parts.scheme == "http" and not _near(host):
        raise GiveUp("This hub address is not safe. Use https://, because the pictures of your screen go there.")
    return f"{'wss' if parts.scheme == 'https' else 'ws'}://{parts.netloc}/ws/host"


def _near(host: str) -> bool:
    """This computer or the home network."""
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return host == "localhost" or host.endswith(".local")


class Tokens:
    """The token this computer got when it was paired, per hub and kind of screen."""

    def __init__(self, file: Path = SAVED):
        self._file = file

    def _all(self) -> dict:
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def get(self, key: str) -> str | None:
        return self._all().get(key)

    def set(self, key: str, token: str | None) -> None:
        data = {k: v for k, v in {**self._all(), key: token}.items() if v}
        self._file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        handle, name = tempfile.mkstemp(dir=self._file.parent)
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(data, out)
        os.replace(name, self._file)


class Host:
    def __init__(self, screen: Screen, url: str, *, code: str | None, tokens: Tokens, say=print):
        self.screen, self.url, self.code, self.tokens, self.say = screen, url, code, tokens, say
        self._key = f"{url} {screen.kind}"
        self._jobs: asyncio.Queue = asyncio.Queue()

    async def run(self) -> None:
        """Stay connected until the hub says no or the owner presses Ctrl+C."""
        import websockets
        from websockets.asyncio.client import connect

        wait = 1.0
        while True:
            try:
                async with connect(self.url, max_size=1024 * 1024, open_timeout=20) as socket:
                    await self._hello(socket)
                    wait = 1.0
                    await self._serve(socket)
            except websockets.ConnectionClosed as closed:
                code = closed.rcvd.code if closed.rcvd else 0
                if code == WRONG:
                    if not self.code:
                        self.tokens.set(self._key, None)
                    raise GiveUp("The hub does not know this computer. Make a new pairing code in the Skydive app.") from None
                if code == SLOW_DOWN:
                    raise GiveUp("Too many wrong codes. Wait 5 minutes and try again.") from None
                self.say("The hub closed the connection. Trying again.")
            except (OSError, asyncio.TimeoutError, websockets.WebSocketException) as error:
                self.say(f"No connection to the hub ({type(error).__name__}). Trying again in {wait:.0f} seconds.")
            await asyncio.sleep(wait * random.uniform(0.7, 1.3))
            wait = min(30, wait * 2)

    async def _hello(self, socket) -> None:
        saved = self.tokens.get(self._key)
        proof = {"code": self.code} if self.code else {"token": saved} if saved else None
        if not proof:
            raise GiveUp("This computer is not paired yet. Make a pairing code in the Skydive app and add --pair CODE.")
        await socket.send(json.dumps({"type": "hello", "kind": self.screen.kind, "name": self.screen.name, **proof}))
        answer = json.loads(await asyncio.wait_for(socket.recv(), 20))
        if answer.get("type") != "paired":
            raise GiveUp("The hub gave an answer that this program does not know.")
        if answer.get("token"):
            self.tokens.set(self._key, answer["token"])
        self.code = None  # a code works once; from now on the token counts
        self.say(f"Connected. {self.screen.name} can now be seen and controlled through {self.url.split('/')[2]}. Press Ctrl+C to end it.")

    async def _serve(self, socket) -> None:
        self._jobs = asyncio.Queue()
        worker = asyncio.create_task(self._work(socket))
        try:
            async for raw in socket:
                try:
                    message = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(message, dict):
                    continue
                if message.get("type") == "stop":
                    # Stop does not wait in line: it empties the line and ends what is running.
                    while not self._jobs.empty():
                        await self._fail(socket, self._jobs.get_nowait(), "Stopped.")
                    if hasattr(self.screen, "halt"):
                        self.screen.halt()
                else:
                    self._jobs.put_nowait(message)
        finally:
            if hasattr(self.screen, "halt"):
                self.screen.halt()  # nobody watches any more
            worker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await worker

    @staticmethod
    async def _fail(socket, message: dict, error: str, ask: bool = False) -> None:
        await socket.send(json.dumps({"type": "result", "id": message.get("id"), "ok": False, "error": error, **({"ask_owner": True} if ask else {})}))

    async def _work(self, socket) -> None:
        while True:
            message = await self._jobs.get()
            try:
                answer = await self._answer(message)
            except AskOwner as wish:
                await self._fail(socket, message, str(wish), ask=True)
            except (ScreenError, BadAction) as error:
                await self._fail(socket, message, str(error))
            except Exception as error:  # the class only: the text could hold what was typed
                await self._fail(socket, message, f"The computer could not do it ({type(error).__name__}).")
            else:
                await socket.send(answer)

    async def _answer(self, message: dict) -> str | bytes:
        number, kind = message.get("id"), message.get("type")
        if kind == "look":
            frame = await self.screen.look()
            return pack({**frame_header(self.screen.id, frame), "id": number, "elements": [element_dict(e) for e in frame.elements]}, frame.jpeg)
        result = {"type": "result", "id": number, "ok": True}
        if kind == "probe":
            target = await self.screen.probe(action_from(message.get("action"))) if hasattr(self.screen, "probe") else None
            if target:
                result["target"] = {"label": target.label, "role": target.role, "secret": target.secret, "context": target.context, "readable": target.readable}
        elif kind == "do":
            action = action_from(message.get("action"))
            run = self.screen.do_approved if message.get("approved") and hasattr(self.screen, "do_approved") else self.screen.do
            await run(action)
        else:
            raise ScreenError("This host does not know that. Update it.")
        return json.dumps(result)


def make_screen(kind: str) -> Screen:
    if kind == "desktop":
        from .screens.desktop import DesktopScreen

        return DesktopScreen("desktop", platform.node()[:40] or "Computer")
    from .screens.iphone import IPhoneScreen

    return IPhoneScreen("iphone", "iPhone")


async def _run(options: argparse.Namespace) -> None:
    screen = make_screen(options.screen)
    try:
        frame = await screen.look()  # find problems with permissions before anybody waits for a picture
        print(f"The screen works: {frame.width} x {frame.height}, {len(frame.elements)} controls found.")
        await Host(screen, socket_url(options.hub), code=options.pair, tokens=Tokens()).run()
    finally:
        await screen.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="skydive.host", description="Offer this computer's screen, or an iPhone connected to it, to your Skydive hub.")
    parser.add_argument("--hub", required=True, help="address of your hub, like https://name.example.com")
    parser.add_argument("--pair", metavar="CODE", help="code from the Skydive app; only needed the first time")
    parser.add_argument("--screen", choices=("desktop", "iphone"), default="desktop")
    options = parser.parse_args(argv)
    try:
        asyncio.run(_run(options))
    except KeyboardInterrupt:
        print("\nEnded. The hub can no longer see this screen.")
    except (GiveUp, ScreenError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
