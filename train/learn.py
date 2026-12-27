"""The training loop. One screenshot is one step. It can stop at any time and go on in a later session."""
from __future__ import annotations

import os
import random
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import torch

from skydive.pilot.prompt import to_json, user_text
from skydive.types import Action, Element
from train.encode import Encoder, Tokens
from train.make_data import load
from train.model import Bonsai
from train.server import Stop
from train.ternary import Rule
from train.vision import Vision


@dataclass
class Plan:
    hours: float = 8.0          # time for this session
    epochs: int = 3
    seed: int = 1
    check_every: int = 250      # steps between looks at the validation screens
    check_count: int = 96       # validation screens per look
    patience: int = 10          # looks without progress before it stops
    save_minutes: float = 20.0
    min_steps: int = 300        # if fewer steps fit into the session, it is not worth starting


@dataclass
class Item:
    image: Path
    tokens: Tokens


def prepare(data: Path, split: str, encoder: Encoder, limit: int | None = None) -> list[Item]:
    """Examples as token ids. The text is made by the same functions the pilot uses later."""
    items = []
    for e in load(data / f"{split}.jsonl")[:limit]:
        text = user_text(e["step"], [Element(**c) for c in e["controls"]], [Action(**a) for a in e["history"]])
        items.append(Item(data / e["image"], encoder(text, to_json(Action(**e["answer"])))))
    if not items:
        raise Stop(f"no examples in {split}.jsonl")
    return items


def pick(count: int, seed: int, step: int) -> int:
    """Which example a step uses: a new random order in every round, the same again after a restart."""
    order = list(range(count))
    random.Random(f"{seed}/{step // count}").shuffle(order)
    return order[step % count]


def save(path: Path, state: dict[str, Any]) -> None:
    """Write next to the old file first, so a session that ends in the middle never leaves a broken one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    torch.save(state, part)
    os.replace(part, path)


def restore(path: Path) -> dict[str, Any]:
    try:
        return torch.load(path, map_location="cpu", weights_only=True)
    except Exception as e:                                      # torch raises many kinds here
        raise Stop(f"the saved training state cannot be read ({path}): {e}") from e


class Learner:
    def __init__(self, model: Bonsai, vision: Vision, train: list[Item], valid: list[Item], folder: Path, base_sha256: str,
                 plan: Plan, say=print):
        self.model, self.vision, self.train, self.valid = model, vision, train, valid
        self.folder, self.base, self.plan, self.say = folder, base_sha256, plan, say
        self.step, self.best, self.best_step, self.start, self.looks, self.log = 0, float("inf"), 0, None, 0, []

    # ---- saving and going on
    def store(self) -> None:
        save(self.folder / "last.pt", {
            "base_sha256": self.base, "rule": asdict(self.model.rule), "seed": self.plan.seed, "examples": len(self.train),
            "step": self.step, "best": self.best, "best_step": self.best_step, "start": self.start, "looks": self.looks,
            "log": self.log, "codes": self.model.codes(), "counters": self.model.counters()})

    def store_best(self) -> None:
        save(self.folder / "best.pt", {"base_sha256": self.base, "step": self.step, "loss": self.best, "codes": self.model.codes()})

    def go_on(self) -> bool:
        path = self.folder / "last.pt"
        if not path.exists():
            return False
        s = restore(path)
        if s["base_sha256"] != self.base:
            raise Stop("the saved training state was made with another base model file. Delete the folder "
                       f"{self.folder} to start again, or use the old base file.")
        if s["rule"] != asdict(self.model.rule) or s["seed"] != self.plan.seed or s["examples"] != len(self.train):
            raise Stop("the settings differ from the saved training state: "
                       f"saved {s['rule']}, seed {s['seed']}, {s['examples']} examples. Use the same ones to go on.")
        self.model.load(s["codes"], s["counters"])
        for name in ("step", "best", "best_step", "start", "looks", "log"):
            setattr(self, name, s[name])
        self.say(f"Going on at step {self.step}. Best so far: {self.best:.4f} at step {self.best_step}.")
        return True

    # ---- one step, one look
    def loss(self, item: Item) -> torch.Tensor:
        features, grid = self.vision(item.image.read_bytes())
        t, on = item.tokens, self.model.device
        return self.model.loss(torch.tensor(t.before, device=on), features, grid, torch.tensor(t.after, device=on), t.n_answer)

    def look(self) -> float:
        with torch.no_grad():
            losses = [self.loss(i).item() for i in self.valid[: self.plan.check_count]]
        return sum(losses) / len(losses)

    def judge(self) -> bool:
        """Look at the validation screens and keep the weights if they are the best so far. False means: stop."""
        if self.log and self.log[-1][0] == self.step:
            return self.looks < self.plan.patience              # this step was looked at already
        now = self.look()
        if now != now:
            raise Stop("the loss on the validation screens is not a number")
        if self.start is None:
            self.start = now
        if now < self.best:
            self.best, self.best_step, self.looks = now, self.step, 0
            self.store_best()
        else:
            self.looks += 1
        self.log.append([self.step, now])
        self.say(f"step {self.step}: validation loss {now:.4f} (start {self.start:.4f}, best {self.best:.4f} at {self.best_step})")
        return self.looks < self.plan.patience

    def run(self) -> str:
        """Returns why it ended: finished, no more progress, or time."""
        plan, total = self.plan, self.plan.epochs * len(self.train)
        try:
            going_on = self.go_on()
            if self.step >= total or self.looks >= plan.patience:
                return "finished" if self.step >= total else "no more progress"
            if not going_on:
                self.judge()
            begin = saved = time.monotonic()
            first, recent = self.step, []
            self.model.learn(True)
            while self.step < total:
                item = self.train[pick(len(self.train), plan.seed, self.step)]
                loss = self.loss(item)
                value = loss.item()
                if value != value or value == float("inf"):
                    raise Stop(f"the loss is not a number at step {self.step} ({item.image.name})")
                loss.backward()
                self.step += 1
                recent = recent[-99:] + [value]
                spent, done = time.monotonic() - begin, self.step - first
                if done == 20:
                    fit = int(plan.hours * 3600 / (spent / done))
                    self.say(f"{spent / done:.2f} seconds per step. About {fit} steps fit into this session, {total - first} are left.")
                    if not going_on and min(fit, total) < plan.min_steps:
                        raise Stop(f"only {min(fit, total)} steps would fit, which is too few to learn anything useful")
                if self.step % plan.check_every == 0:
                    self.say(f"step {self.step}: training loss {sum(recent) / len(recent):.4f}")
                    if not self.judge():
                        self.store()
                        return "no more progress"
                if time.monotonic() - saved > plan.save_minutes * 60:
                    self.store()
                    saved = time.monotonic()
                if spent > plan.hours * 3600:
                    self.judge()
                    self.store()
                    return "time"
            self.judge()
            self.store()
            return "finished"
        except torch.OutOfMemoryError as e:
            raise Stop("the graphics memory is full. Nothing else may run on this GPU at the same time. "
                       f"The last saved step is kept. Details: {str(e)[:300]}") from e
        except FloatingPointError as e:
            raise Stop(f"{e} at step {self.step}. The last saved step is kept.") from e
        finally:
            self.model.learn(False)


__all__ = ["Item", "Learner", "Plan", "Rule", "prepare"]
