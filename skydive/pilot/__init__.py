"""The pilot: the small fast model that finds and clicks things, and asks Claude when it is unsure."""
from __future__ import annotations

from skydive.types import Pilot


def make_pilot(spec: str) -> Pilot:
    """"fake" needs no model. "llama:http://127.0.0.1:8080" uses a llama.cpp server on that address."""
    kind, _, rest = spec.strip().partition(":")
    if kind == "fake" and not rest:
        from skydive.pilot.fake import FakePilot
        return FakePilot()
    if kind == "llama" and rest:
        from skydive.pilot.llama import LlamaPilot
        return LlamaPilot(rest)
    raise ValueError(f"unknown pilot {spec!r}: use fake or llama:http://127.0.0.1:8080")


__all__ = ["make_pilot"]
