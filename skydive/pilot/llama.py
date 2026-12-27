"""The pilot that talks to a local llama.cpp llama-server.

One screenshot and one step go in, one checked action comes out. Anything else (no answer in time,
broken JSON, made-up text, low probability) becomes an "ask" action, never a click.
"""
from __future__ import annotations

import asyncio
import base64
import ipaddress
import json
import math
import os
import re
import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from skydive.pilot import prompt
from skydive.types import Action, Frame, PilotStep

MAX_REPLY = 2_000_000        # bytes; a normal reply is a few kB
MAX_TOKENS = 256
POINTING = {"tap", "double_tap", "long_press", "right_click", "drag"}


def _is_private(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host          # a bare machine or container name
    return ip.is_loopback or ip.is_private


def _spans(raw: str, tokens: list[dict[str, Any]]) -> list[tuple[int, int, dict[str, Any]]]:
    """Which bytes of the answer each token wrote."""
    out, at = [], 0
    for t in tokens:
        size = len(bytes(t["bytes"])) if t.get("bytes") is not None else len(t["token"].encode())
        out.append((at, at + size, t))
        at += size
    if at < len(raw.encode()):
        raise prompt.BadAnswer("the server sent no token probabilities")
    return out


def _chance(token: dict[str, Any], near_digits: bool = False) -> float:
    """Probability of a token. For a digit, the digits right next to it count too: 49x and 50x are the same place."""
    p = math.exp(min(0.0, float(token["logprob"])))
    text = token["token"]
    if near_digits and len(text) == 1 and text.isdigit():
        for other in token.get("top_logprobs", []):
            alt = other["token"]
            if len(alt) == 1 and alt.isdigit() and abs(int(alt) - int(text)) == 1:
                p += math.exp(min(0.0, float(other["logprob"])))
    return min(1.0, p)


def confidence(raw: str, action: Action, tokens: list[dict[str, Any]]) -> float:
    """How sure the model was: chance of the action name times the chance of its least certain coordinate (or key)."""
    spans = _spans(raw, tokens)

    def over(start: int, end: int, near: bool = False) -> float:
        return math.prod(_chance(t, near) for a, b, t in spans if a < end and b > start)

    def field(name: str, pattern: str) -> tuple[int, int]:
        m = re.search(rf'"{name}":\s*"?({pattern})', raw)
        assert m is not None                # raw was parsed already
        return len(raw[: m.start(1)].encode()), len(raw[: m.end(1)].encode())

    p = over(*field("action", r"\w+"))
    if action.action in POINTING:
        each = []
        for name in prompt.FIELDS[action.action]:
            start, end = field(name, r"\d+")
            # the last digit moves the point by at most 9 of 1000, so it does not count
            each.append(over(start, end - 1 if end - start > 1 else end, near=True))
        p *= min(each)
    elif action.action == "key":
        p *= over(*field("text", r"\w+"))
    return p


class LlamaPilot:
    def __init__(self, url: str):
        """url may carry settings: http://127.0.0.1:8080?min_confidence=0.6&timeout=90"""
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("the pilot address must look like llama:http://127.0.0.1:8080")
        if parts.scheme == "http" and not _is_private(parts.hostname):
            raise ValueError("screenshots would travel unencrypted: use https for a server on the internet")
        options = {k: float(v[-1]) for k, v in parse_qs(parts.query).items()}
        self.min_confidence = options.pop("min_confidence", 0.5)
        self.timeout = options.pop("timeout", 60.0)
        if options:
            raise ValueError(f"unknown pilot setting: {', '.join(options)}")
        if not (0 <= self.min_confidence <= 1 and 0 < self.timeout <= 600):
            raise ValueError("min_confidence goes from 0 to 1, timeout from 0 to 600 seconds")
        self.name = "llama.cpp"
        key = os.environ.get("SKYDIVE_PILOT_KEY")      # if llama-server runs with --api-key
        self._base = f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}"
        self._headers = {"Authorization": f"Bearer {key}"} if key else {}

    def _client(self, timeout: float) -> httpx.AsyncClient:
        # no proxy and no redirects: the screenshot goes to this one server only
        return httpx.AsyncClient(base_url=self._base, headers=self._headers, timeout=timeout,
                                 trust_env=False, follow_redirects=False)

    async def ready(self) -> bool:
        """True only if the server is up and has its image part loaded. Without it the model would click blind."""
        try:
            async with asyncio.timeout(5), self._client(5) as client:
                if (await client.get("/health")).status_code != 200:
                    return False
                props = (await client.get("/props")).json()
        except (httpx.HTTPError, ValueError, TimeoutError):
            return False
        if not isinstance(props, dict):
            return False
        if props.get("model_alias"):
            self.name = os.path.basename(str(props["model_alias"])).removesuffix(".gguf")[:60]
        return (props.get("modalities") or {}).get("vision") is True

    async def next_action(self, *, instruction: str, frame: Frame, history: list[Action]) -> PilotStep:
        started = time.monotonic()
        raw = ""

        def ask(why: str, sure: float = 0.0) -> PilotStep:
            return PilotStep(Action("ask", text=why), sure, raw, int((time.monotonic() - started) * 1000))

        try:
            async with asyncio.timeout(self.timeout):
                answer, tokens = await self._request(self._body(instruction, frame, history))
        except (TimeoutError, httpx.TimeoutException):
            return ask("The small model took too long to answer.")
        except httpx.HTTPError as e:
            return ask(f"The small model could not be reached ({type(e).__name__}).")
        except prompt.BadAnswer as e:
            return ask(f"The small model gave no usable answer ({e}).")
        try:
            action = prompt.parse(answer)
            raw = answer if action.action != "type" else prompt.describe(action)    # typed text stays out of logs
            prompt.check_against_step(action, instruction)
            sure = confidence(answer, action, tokens)
        except prompt.BadAnswer as e:
            return ask(f"The small model gave no usable answer ({e}).")
        except (KeyError, TypeError, ValueError):
            return ask("The small model gave no usable answer (bad token probabilities).")
        if action.action != "ask" and sure < self.min_confidence:
            return ask(f"The small model is not sure ({sure:.0%}). Its guess was: {prompt.describe(action)}.", sure)
        return PilotStep(action, sure, raw, int((time.monotonic() - started) * 1000))

    def _body(self, instruction: str, frame: Frame, history: list[Action]) -> dict[str, Any]:
        image = "data:image/jpeg;base64," + base64.b64encode(frame.jpeg).decode()
        text = prompt.user_text(instruction, frame.elements, history)
        return {
            "messages": messages(image, text),
            "temperature": 0,
            "max_tokens": MAX_TOKENS,
            "grammar": prompt.grammar(),
            "logprobs": True,
            "top_logprobs": 10,
            "chat_template_kwargs": {"enable_thinking": False},
            "stream": False,
        }

    async def _request(self, body: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
        async with self._client(self.timeout) as client:
            async with client.stream("POST", "/v1/chat/completions", json=body) as reply:
                if reply.status_code != 200:
                    raise prompt.BadAnswer(f"server error {reply.status_code}")
                data = bytearray()
                async for chunk in reply.aiter_bytes():
                    data += chunk
                    if len(data) > MAX_REPLY:
                        raise prompt.BadAnswer("the reply is far too long")
        try:
            choice = json.loads(data)["choices"][0]
            answer, tokens = choice["message"]["content"], choice["logprobs"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise prompt.BadAnswer("the server sent an unexpected reply") from e
        if not isinstance(answer, str) or not isinstance(tokens, list):
            raise prompt.BadAnswer("the server sent an unexpected reply")
        return answer, tokens


def messages(image_url: str, text: str) -> list[dict[str, Any]]:
    """The chat as the server gets it. Training renders the same messages through the same server."""
    return [
        {"role": "system", "content": prompt.SYSTEM},
        {"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": image_url}},
            {"type": "text", "text": text},
        ]},
    ]
