"""Turn examples into token ids by asking the same llama-server that is used later.

This way the chat format and the tokenizer cannot differ between training and use.
"""
from __future__ import annotations

from dataclasses import dataclass

import httpx

from skydive.pilot.llama import messages
from train.server import Stop

_PIXEL = ("data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIs"
          "IxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAI"
          "AQEAAD8AVN//2Q==")
_MARK = "SKYDIVE-STEP-GOES-HERE"


@dataclass
class Tokens:
    before: list[int]       # up to and including <|vision_start|>
    after: list[int]        # <|vision_end|>, the step, the start of the answer, the answer
    n_answer: int           # how many tokens at the end of `after` are the answer


class Encoder:
    def __init__(self, url: str):
        self.http = httpx.Client(base_url=url, timeout=60, trust_env=False)
        marker = self.http.get("/props").json()["media_marker"]
        r = self.http.post("/apply-template", json={"messages": messages(_PIXEL, _MARK),
                                                    "chat_template_kwargs": {"enable_thinking": False}})
        text = r.json().get("prompt", "")
        if r.status_code != 200 or text.count(marker) != 1 or text.count(_MARK) != 1:
            raise Stop("the chat format of this model file does not take one image and one text")
        front, rest = text.split(marker)
        self.between, self.behind = rest.split(_MARK)
        # the server puts these around every image; do not double them if the chat format has them already
        self.open = "" if front.endswith("<|vision_start|>") else "<|vision_start|>"
        self.close = "" if self.between.startswith("<|vision_end|>") else "<|vision_end|>"
        self.before = self.tokens(front + self.open)
        self.end = self.tokens("<|im_end|>")
        if len(self.tokens("<|vision_start|>")) != 1 or len(self.end) != 1:
            raise Stop("the tokenizer of this model file does not know the image and chat markers")

    def tokens(self, text: str) -> list[int]:
        return self.http.post("/tokenize", json={"content": text, "parse_special": True}).raise_for_status().json()["tokens"]

    def __call__(self, user_text: str, answer: str) -> Tokens:
        front = self.tokens(self.close + self.between + user_text + self.behind)
        reply = self.tokens(answer) + self.end
        return Tokens(self.before, front + reply, len(reply))
