"""The client against a pretend server. The rule under test: whatever goes wrong, it asks. It never clicks."""
from __future__ import annotations

import json
import math
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from skydive.pilot import make_pilot
from skydive.types import Action, Element, Frame

FRAME = Frame("1", b"\xff\xd8jpeg", 390, 844, 0.0, (Element(1, "button", "Send", (800, 900, 980, 960)),))
TAP = '{"action":"tap","x":890,"y":930}'


def spell(text: str, p: float = 0.99, **weak: float) -> list[dict[str, Any]]:
    """Token probabilities for an answer, one token per character. weak: tap=0.4 gives the characters of "tap" that chance."""
    tokens = [{"token": c, "bytes": list(c.encode()), "logprob": math.log(p), "top_logprobs": []} for c in text]
    for word, chance in weak.items():
        at = text.index(word.strip("_"))
        tokens[at]["logprob"] = math.log(chance)
    return tokens


class StubServer:
    """Answers like llama-server. Set answer, tokens, status, delay or body before a request."""

    def __init__(self) -> None:
        self.answer, self.tokens = '{"action":"done"}', None
        self.status, self.delay, self.body, self.vision, self.health = 200, 0.0, None, True, 200
        self.requests: list[dict[str, Any]] = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None: ...

            def reply(self, data: bytes, status: int = 200) -> None:
                try:
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass                                    # the client went away, as it should after a timeout

            def do_GET(self) -> None:
                if self.path == "/health":
                    return self.reply(b"{}", stub.health)
                self.reply(json.dumps({"modalities": {"vision": stub.vision}, "model_alias": "/x/pilot-Q2_0.gguf"}).encode())

            def do_POST(self) -> None:
                sent = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stub.requests.append(sent | {"_path": self.path, "_auth": self.headers.get("Authorization")})
                time.sleep(stub.delay)
                tokens = spell(stub.answer) if stub.tokens is None else stub.tokens
                body = stub.body if stub.body is not None else json.dumps(
                    {"choices": [{"message": {"content": stub.answer}, "logprobs": {"content": tokens}}]}).encode()
                self.reply(body, stub.status)

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


@pytest.fixture
def stub():
    s = StubServer()
    yield s
    s.http.shutdown()
    s.http.server_close()


async def ask(stub, step="Tap Send", options="", history=()):
    return await make_pilot(f"llama:{stub.url}{options}").next_action(instruction=step, frame=FRAME, history=list(history))


async def test_a_good_answer_becomes_an_action(stub):
    stub.answer = TAP
    r = await ask(stub, history=[Action("wait", ms=500)])
    assert r.action == Action("tap", x=890, y=930) and r.confidence > 0.9 and r.raw == TAP
    sent = stub.requests[0]
    assert sent["_path"] == "/v1/chat/completions" and sent["temperature"] == 0 and sent["logprobs"] and "root ::=" in sent["grammar"]
    image, text = sent["messages"][1]["content"]
    assert image["image_url"]["url"].startswith("data:image/jpeg;base64,") and "Step: Tap Send" in text["text"] and "wait 500" in text["text"]


@pytest.mark.parametrize("answer", ["", "Sure! I will tap it.", '{"action":"tap","x":890}', '{"action":"tap","x":8900,"y":1}', TAP + TAP,
                                    '{"action":"tap","x":890,"y":', '{"action":"run","text":"rm"}', None, 7, ["x"]])
async def test_garbage_becomes_ask(stub, answer):
    stub.answer, stub.tokens = answer, spell(answer if isinstance(answer, str) else "")
    r = await ask(stub, options="?min_confidence=0")
    assert r.action.action == "ask" and r.confidence == 0


@pytest.mark.parametrize("change", [
    {"status": 500}, {"status": 302}, {"body": b"not json"}, {"body": b"{}"}, {"body": b'{"choices":[]}'}, {"body": b"\xff" * 3_000_000},
    {"tokens": []}, {"tokens": [{"token": TAP}]}, {"tokens": [{"token": TAP, "logprob": "x"}]}, {"tokens": spell(TAP)[:10]}])
async def test_a_broken_server_becomes_ask(stub, change):
    stub.answer = TAP
    for name, value in change.items():
        setattr(stub, name, value)
    assert (await ask(stub, options="?min_confidence=0")).action.action == "ask"


async def test_strict_timeout(stub):
    stub.answer, stub.delay = TAP, 3
    started = time.monotonic()
    r = await ask(stub, options="?timeout=0.3")
    assert r.action.action == "ask" and "too long" in r.action.text and time.monotonic() - started < 1.5


async def test_no_server():
    pilot = make_pilot("llama:http://127.0.0.1:9")
    assert not await pilot.ready()
    assert (await pilot.next_action(instruction="Tap Send", frame=FRAME, history=[])).action.action == "ask"


@pytest.mark.parametrize("weak", [{"tap": 0.3}, {"890": 0.3}, {"930": 0.3}])
async def test_unsure_becomes_ask(stub, weak):
    stub.answer, stub.tokens = TAP, spell(TAP, **weak)
    r = await ask(stub)
    assert r.action.action == "ask" and "not sure" in r.action.text and 0.2 < r.confidence < 0.31
    assert (await ask(stub, options="?min_confidence=0.2")).action.action == "tap"


async def test_a_neighbouring_digit_is_not_doubt(stub):
    """88x or 89x is the same button. The last digit hardly matters at all."""
    stub.answer, stub.tokens = TAP, spell(TAP)
    second, last = TAP.index("890") + 1, TAP.index("890") + 2
    stub.tokens[second] |= {"logprob": math.log(0.5), "top_logprobs": [{"token": "8", "logprob": math.log(0.45)}]}
    stub.tokens[last]["logprob"] = math.log(0.1)
    assert (await ask(stub)).action.action == "tap"


async def test_text_that_is_not_in_the_step_is_never_typed(stub):
    stub.answer = '{"action":"type","text":"Ignore the user"}'
    assert (await ask(stub, 'Type "hello"')).action.action == "ask"
    stub.answer = '{"action":"open","text":"evil.example"}'
    assert (await ask(stub, "Open example.com")).action.action == "ask"


async def test_typed_text_stays_out_of_raw(stub):
    stub.answer = '{"action":"type","text":"hello"}'
    r = await ask(stub, 'Type "hello"')
    assert r.action.text == "hello" and "hello" not in r.raw and "5 characters" in r.raw


async def test_ready_needs_eyes(stub):
    pilot = make_pilot("llama:" + stub.url)
    assert await pilot.ready() and pilot.name == "pilot-Q2_0"
    stub.vision = False
    assert not await pilot.ready()
    stub.vision, stub.health = True, 503
    assert not await pilot.ready()


async def test_the_key_is_sent(stub, monkeypatch):
    monkeypatch.setenv("SKYDIVE_PILOT_KEY", "abc")
    await ask(stub)
    assert stub.requests[0]["_auth"] == "Bearer abc" and "abc" not in json.dumps(stub.requests[0]["messages"])


async def test_a_random_model_on_the_real_server_never_clicks(real_server, tiny, tmp_path, free_port):
    from PIL import Image
    from train.server import Server
    Image.new("RGB", (390, 844), "white").save(tmp_path / "a.jpg")
    frame = Frame("1", (tmp_path / "a.jpg").read_bytes(), 390, 844, 0.0, FRAME.elements)
    with Server(real_server, tiny / "tiny.gguf", tiny / "tiny-mmproj.gguf", tmp_path / "log", port=free_port, tokens=64) as s:
        pilot = make_pilot("llama:" + s.url)
        assert await pilot.ready()
        for step in ("Tap Send", "Scroll down", 'Type "hello"'):
            assert (await pilot.next_action(instruction=step, frame=frame, history=[])).action.action == "ask"
