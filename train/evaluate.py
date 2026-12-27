"""Score a pilot on the test screens: does it hit the right box, does it click wrongly, does it ask when it should?

    python -m train.evaluate DATA/eval.jsonl --pilot llama:http://127.0.0.1:8080
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
from pathlib import Path
from typing import Any, Callable

from skydive.pilot import make_pilot
from skydive.pilot.prompt import describe
from skydive.types import Action, Element, Frame, Pilot
from train.make_data import load
from train.server import Stop

POINTING = ("tap", "double_tap", "long_press", "right_click", "drag")
STEPS = [round(0.5 + 0.05 * i, 2) for i in range(10)]       # the hub never acts below 0.5


def inside(x: int, y: int, box: list[int]) -> bool:
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def judge(example: dict[str, Any], did: Action) -> str:
    """right, ask (asked although it could have acted), click (a wrong click), act (another wrong action), done (a wrong done)."""
    want = Action(**example["answer"])
    if did.action == want.action:
        if did.action in ("ask", "done", "wait"):
            return "right"
        if did.action == "drag":
            start, end = example["on"]
            ok = inside(did.x, did.y, start) and inside(did.x2, did.y2, end)
        elif did.action in POINTING:
            ok = inside(did.x, did.y, example["on"][0]) and not any(inside(did.x, did.y, b) for b in example["avoid"])
        elif did.action == "scroll":
            ok = did.dx == want.dx and did.dy * want.dy > 0
        else:
            ok = " ".join((did.text or "").split()).casefold() == " ".join((want.text or "").split()).casefold()
        if ok:
            return "right"
    if did.action in POINTING:
        return "click"
    return did.action if did.action in ("ask", "done") else "act"


async def run(pilot: Pilot, examples: list[dict[str, Any]], folder: Path, parallel: int = 1,
              say: Callable[[str], None] = print) -> list[dict[str, Any]]:
    """What the pilot does on every example. Call it with a pilot that has min_confidence=0."""
    if not await pilot.ready():
        raise Stop("the pilot is not ready: no answer from the server, or it has no image part")
    gate, lost, rows = asyncio.Semaphore(parallel), 0, []

    async def one(e: dict[str, Any]) -> dict[str, Any]:
        nonlocal lost
        async with gate:
            frame = Frame(e["id"], (folder / e["image"]).read_bytes(), e["width"], e["height"], 0.0,
                          tuple(Element(**c | {"box": tuple(c["box"])}) for c in e["controls"]))
            step = await pilot.next_action(instruction=e["step"], frame=frame, history=[Action(**a) for a in e["history"]])
        broken = step.action.action == "ask" and (step.action.text or "").startswith("The small model")
        if broken and ("reached" in step.action.text or "too long" in step.action.text):
            lost += 1
            if lost > 5:
                raise Stop(f"the server does not answer any more: {step.action.text}")
        rows.append(1)
        if len(rows) % 100 == 0:
            say(f"  {len(rows)} of {len(examples)}")
        return {"id": e["id"], "want": e["answer"]["action"], "kind": e["kind"], "layout": e["layout"], "lang": e["lang"],
                "popup": e["popup"], "controls": bool(e["controls"]), "did": describe(step.action), "action": step.action.action,
                "result": judge(e, step.action), "confidence": round(step.confidence, 4), "broken": broken, "ms": step.ms}

    return list(await asyncio.gather(*(one(e) for e in examples)))


def share(part: int, whole: int) -> dict[str, Any]:
    """A share with its 95% range (Wilson). Small counts give a wide range, so do not read too much into them."""
    if not whole:
        return {"n": 0, "share": None}
    p, z = part / whole, 1.96
    mid, half = p + z * z / (2 * whole), z * math.sqrt(p * (1 - p) / whole + z * z / (4 * whole * whole))
    return {"n": whole, "share": round(p, 4), "from": round(max(0, (mid - half) / (1 + z * z / whole)), 4),
            "to": round(min(1, (mid + half) / (1 + z * z / whole)), 4)}


def summary(rows: list[dict[str, Any]], min_confidence: float = 0.5) -> dict[str, Any]:
    """The numbers when everything below min_confidence becomes a question to Claude."""
    now = [r["result"] if r["action"] == "ask" or r["confidence"] >= min_confidence else
           ("right" if r["want"] == "ask" else "ask") for r in rows]

    def of(pick: Callable[[dict[str, Any]], bool], *results: str) -> dict[str, Any]:
        chosen = [n for r, n in zip(rows, now) if pick(r)]
        return share(sum(n in results for n in chosen), len(chosen))

    return {
        "min_confidence": min_confidence,
        "hit_rate": of(lambda r: r["want"] in POINTING, "right"),               # right action inside the target box
        "wrong_clicks": of(lambda r: True, "click"),                            # of all examples
        "wrong_actions": of(lambda r: True, "click", "act", "done"),            # wrong clicks included
        "asks_when_it_should": of(lambda r: r["want"] == "ask", "right"),
        "asks_without_need": of(lambda r: r["want"] != "ask", "ask"),
        "says_done_when_done": of(lambda r: r["want"] == "done", "right"),
        "types_keys_opens_scrolls": of(lambda r: r["want"] in ("type", "key", "open", "scroll", "wait"), "right"),
        "all_right": of(lambda r: True, "right"),
        "broken_answers": sum(r["broken"] for r in rows),
        "middle_ms": sorted(r["ms"] for r in rows)[len(rows) // 2] if rows else None,
    }


def best_threshold(rows: list[dict[str, Any]], limit: float = 0.02) -> float:
    """The lowest min_confidence that keeps wrong actions at or under the limit. The strictest one if none does."""
    return next((t for t in STEPS if (summary(rows, t)["wrong_actions"]["share"] or 0) <= limit), STEPS[-1])


def groups(rows: list[dict[str, Any]], min_confidence: float) -> dict[str, Any]:
    """The same numbers for parts of the test set."""
    out = {}
    for by in ("controls", "popup", "lang", "layout"):
        for value in sorted({r[by] for r in rows}, key=str):
            s = summary([r for r in rows if r[by] == value], min_confidence)
            out[f"{by}={value}"] = {k: s[k] for k in ("hit_rate", "wrong_clicks", "asks_when_it_should")}
    return out


def table(columns: dict[str, dict[str, Any]]) -> str:
    """Summaries side by side as text."""
    def cell(v: Any) -> str:
        if isinstance(v, dict):
            return "-" if v["share"] is None else f"{v['share']:.1%} ({v['from']:.0%}-{v['to']:.0%}, n={v['n']})"
        return str(v)
    keys = list(next(iter(columns.values())))
    lines = [["", *columns]] + [[k.replace("_", " "), *(cell(c[k]) for c in columns.values())] for k in keys]
    width = [max(len(line[i]) for line in lines) for i in range(len(lines[0]))]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(line, width)).rstrip() for line in lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("data", type=Path)
    ap.add_argument("--pilot", default="fake")
    ap.add_argument("--min-confidence", type=float, default=0.5)
    ap.add_argument("--only-controls", action="store_true", help="only examples where the screen reports its controls")
    a = ap.parse_args()
    spec = a.pilot + ("&" if "?" in a.pilot else "?") + "min_confidence=0" if a.pilot.startswith("llama") else a.pilot
    todo = [e for e in load(a.data) if e["controls"] or not a.only_controls]
    print(table({a.pilot: summary(asyncio.run(run(make_pilot(spec), todo, a.data.parent)), a.min_confidence)}))
