"""Make training and test screens: invented pages, rendered in Chromium, with exact boxes and the right action.

    python -m train.make_data OUT --train 6000 --eval 400

Writes OUT/train.jsonl, valid.jsonl, eval.jsonl, unseen.jsonl and the screenshots next to them.
  train    15 layouts
  valid    for decisions during training: when to stop, how sure is sure enough
  eval     the same layouts with other words, names and seeds
  unseen   two layouts that never appear in training
The same seed gives the same steps and boxes. No real app, website or person is in the data.

Your own examples can be added with --extra FILE.jsonl in the same format (image paths relative to that file).
No public dataset is built in: none was added because no licence could be confirmed while this was written.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import shutil
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path
from typing import Any

from skydive.pilot.prompt import KEYS, to_json
from skydive.types import Action, Element
from train.pages import SCREENS, UNSEEN, Control, Page, build, keyboard
from train.words import LANGS, SAY, SITES, THINGS, TYPED, UI

PHONES = [(390, 844, 2), (393, 852, 2), (430, 932, 2), (360, 780, 2), (375, 667, 2), (412, 915, 2)]
WIDE = [(1280, 800, 1), (1440, 900, 1), (1920, 1080, 1), (1366, 768, 1), (820, 1180, 1), (1024, 768, 1), (1280, 720, 1.5), (960, 600, 2)]
SAY_LANGS = ("en", "de", "fr", "es")
PER_PAGE = 3
# Real screens name the same thing in different ways, so the control list does too.
ROLES = {"listitem": ("listitem", "link", "button", "control", "cell"), "switch": ("switch", "checkbox"), "file": ("listitem", "file", "button"),
         "textbox": ("textbox", "textbox", "searchbox", "textfield"), "icon": ("icon", "button"), "gridcell": ("gridcell", "button")}
Box = tuple[int, int, int, int]

MEASURE = """() => Object.fromEntries([...document.querySelectorAll('[data-k]')].map(el => {
  const r = el.getBoundingClientRect(), W = innerWidth, H = innerHeight;
  const x1 = Math.max(0, r.left), y1 = Math.max(0, r.top), x2 = Math.min(W, r.right), y2 = Math.min(H, r.bottom);
  let seen = 'no';
  if (x2 - x1 >= 10 && y2 - y1 >= 10 && (y2 - y1) > 0.6 * r.height) {
    const hit = document.elementFromPoint((x1 + x2) / 2, (y1 + y2) / 2);
    seen = hit && el.contains(hit) ? 'yes' : 'covered';
  }
  return [el.dataset.k, {box: [x1 / W, y1 / H, x2 / W, y2 / H].map(v => v * 1000), seen,
                         inner: [...el.querySelectorAll('[data-k]')].map(e => +e.dataset.k)}];
}))"""


class NotHere(Exception):
    """This kind of step does not fit this page. Another kind is tried."""


class Maker:
    """All steps for one rendered page."""

    def __init__(self, page: Page, measured: dict[str, Any], browser_page: Any, folder: Path, name: str, quality: int):
        self.p, self.rng, self.browser, self.folder, self.name, self.quality = page, page.rng, browser_page, folder, name, quality
        self.shots = 0
        self.roles = {role: self.rng.choice(names) for role, names in ROLES.items()}
        self.say = self.rng.choices(SAY_LANGS, [55, 25, 10, 10])[0]
        self.measure(measured)
        self.image = self.shoot()

    def measure(self, m: dict[str, Any]) -> None:
        def whole(b: list[float]) -> Box:                       # rounded inwards: inside this box is inside the control
            return math.ceil(b[0]), math.ceil(b[1]), math.floor(b[2]), math.floor(b[3])
        self.box = {int(k): whole(v["box"]) for k, v in m.items() if v["seen"] != "no"}
        self.free = {int(k) for k, v in m.items() if v["seen"] == "yes"}
        self.inner = {int(k): v["inner"] for k, v in m.items()}

    def shoot(self) -> str:
        path = f"images/{self.name}-{self.shots}.jpg"
        self.shots += 1
        self.browser.screenshot(path=self.folder / path, type="jpeg", quality=self.quality)
        return path

    # ---- finding and naming things
    def usable(self, *roles: str) -> list[Control]:
        return [c for c in self.p.controls if c.id in self.free and not c.disabled and (not roles or c.role in roles)]

    def choose(self, *roles: str) -> Control:
        found = self.usable(*roles)
        if not found:
            raise NotHere
        return self.rng.choice(found)

    def twins(self, c: Control) -> list[Control]:
        """Every control on screen that the same words could mean."""
        return [d for d in self.p.controls if d.id in self.box
                and (d.label.casefold() == c.label.casefold() or (c.word and d.word == c.word))]

    def phrase(self, key: str, *args: str) -> str:
        return self.rng.choice(SAY[key][self.say]).format(*args)

    def label(self, c: Control, noun_ok: bool = True) -> str:
        text = c.label
        if c.word and self.rng.random() < .3:
            text = UI[c.word][self.say]                          # the step may be in another language than the screen
        style = self.rng.random()
        if noun_ok and self.say == "en" and style < .35 and c.role in ("button", "link", "tab", "icon", "textbox"):
            noun = {"textbox": "field", "icon": "app"}.get(c.role, "icon" if c.icon else c.role)
            return f"the {text} {noun}"
        return f'"{text}"' if style < .65 else text

    def name_of(self, c: Control, noun_ok: bool = True) -> str:
        """Words that mean exactly this control, or NotHere."""
        same = self.twins(c)
        if len(same) == 1:
            return self.label(c, noun_ok)
        if c.group and sum(d.group == c.group for d in same) == 1:
            return self.phrase("in_row", self.label(c), c.group)
        raise NotHere

    def point(self, c: Control) -> tuple[int, int]:
        """A point on the control that is not on something inside it."""
        x1, y1, x2, y2 = self.box[c.id]
        for share in (.5, .25, .1, .75):
            x, y = round(x1 + share * (x2 - x1)), (y1 + y2) // 2
            if not any(self.box[i][0] <= x <= self.box[i][2] and self.box[i][1] <= y <= self.box[i][3]
                       for i in self.inner[c.id] if i in self.box):
                return x, y
        raise NotHere

    # ---- one example
    def example(self, kind: str, step: str, answer: Action, on: list[Box] | None = None, avoid: list[Box] | None = None,
                history: list[Action] | None = None, target: int | None = None) -> dict[str, Any]:
        controls = []
        if self.rng.random() < .5:                               # half of all screens report their controls, half do not
            controls = [asdict(Element(c.id, self.roles.get(c.role, c.role), c.label, self.box[c.id], c.secret)) for c in self.p.controls
                        if c.id in self.free and not (c.id == target and self.rng.random() < .1)]
        return {"image": self.image, "layout": "", "kind": kind, "lang": self.p.lang, "say": self.say, "step": step,
                "history": [json.loads(to_json(a)) for a in history or []], "controls": controls,
                "answer": json.loads(to_json(answer)), "on": on or [], "avoid": avoid or []}

    def hit(self, kind: str, step: str, c: Control, action: str = "tap", history: list[Action] | None = None) -> dict[str, Any]:
        x, y = self.point(c)
        inside = [self.box[i] for i in self.inner[c.id] if i in self.box]
        return self.example(kind, step, Action(action, x=x, y=y), [self.box[c.id]], inside, history, c.id)

    def ask(self, kind: str, step: str, question: str) -> dict[str, Any]:
        return self.example(kind, step, Action("ask", text=question[:200]))

    # ---- kinds of steps
    def tap(self) -> dict[str, Any]:
        c = self.choose("button", "link", "tab", "listitem", "icon", "gridcell", "textbox")
        return self.hit("tap", self.phrase("tap", self.name_of(c)), c)

    def switch(self) -> dict[str, Any]:
        c = self.choose("switch")
        want = self.rng.choice(["on", "off"])
        step = self.phrase(want, self.name_of(c))
        return self.example("already", step, Action("done")) if c.state == want else self.hit("tap", step, c)

    def type(self) -> dict[str, Any]:
        c = self.choose("textbox")
        text = self.rng.choice(TYPED[self.p.split])
        step = self.phrase("type", text, self.name_of(c, noun_ok=False))
        stage = self.rng.choice([0, 1, 1, 2])
        if stage == 0:
            return self.hit("tap", step, c)
        x, y = self.point(c)
        did = [Action("tap", x=x, y=y)]
        self.focus(c, text if stage == 2 else "")
        if stage == 1:
            return self.example("type", step, Action("type", text=text), history=did)
        return self.example("done", step, Action("done"), history=did + [Action("type", text=text)])

    def focus(self, c: Control, text: str) -> None:
        """Show the field as tapped, and with the text in it if there is one."""
        keys = keyboard() if self.p.phone and self.point(c)[1] < 560 else ""
        self.browser.evaluate("""([k, text, secret, keys]) => { const e = document.querySelector(`[data-k="${k}"]`);
            e.classList.add('focus'); if (text) e.textContent = secret ? '•'.repeat(text.length) : text;
            if (keys) document.body.insertAdjacentHTML('beforeend', keys); }""", [c.id, text, c.secret, keys])
        self.measure(self.browser.evaluate(MEASURE))
        self.image = self.shoot()

    def type_here(self) -> dict[str, Any]:
        """Claude often taps the field in one step and only says what to type in the next."""
        c = self.choose("textbox")
        text = self.rng.choice(TYPED[self.p.split])
        step = self.phrase("type_here", text)
        stage = self.rng.randint(0, 3)
        if stage == 0:                                            # no field has the cursor yet
            if len(self.usable("textbox")) > 1:
                return self.ask("ask", step, "Which field should I type it in?")
            return self.hit("tap", step, c)
        self.focus(c, text if stage == 3 else "")
        if stage == 3:
            return self.example("done", step, Action("done"), history=[Action("type", text=text)])
        return self.example("type", step, Action("type", text=text))

    def finished(self) -> dict[str, Any]:
        """The step was carried out already. The screen may have changed completely, or not at all."""
        what = self.rng.choice([self.rng.choice(list(UI.values()))[self.p.lang], self.rng.choice(THINGS[self.p.split])])
        x, y = self.rng.randint(20, 980), self.rng.randint(40, 980)
        if self.rng.random() < .5:
            c = self.choose("button", "link", "tab", "listitem")
            what, (x, y) = self.name_of(c), self.point(c)
        kind, did = self.rng.choice([
            ("tap", Action("tap", x=x, y=y)), ("tap", Action("tap", x=x, y=y)), ("down", Action("scroll", x=500, y=500, dy=500)),
            ("up", Action("scroll", x=500, y=500, dy=-500)), ("long", Action("long_press", x=x, y=y)),
            ("double", Action("double_tap", x=x, y=y)), ("right", Action("right_click", x=x, y=y))])
        return self.example("done", self.phrase(kind, what), Action("done"), history=[did])

    def scroll(self) -> dict[str, Any]:
        if not self.p.long or self.p.popup:
            raise NotHere
        kind = self.rng.choice(["down", "up", "until", "until"])
        if kind != "until":
            dy = 500 if kind == "down" else -500
            return self.example("scroll", self.phrase(kind), Action("scroll", x=500, y=500, dy=dy))
        if self.rng.random() < .5:
            c = self.choose("listitem", "button", "link")
            return self.example("already", self.phrase("until", self.name_of(c)), Action("done"))
        return self.example("scroll", self.phrase("until", self.absent()), Action("scroll", x=500, y=500, dy=500))

    def absent(self) -> str:
        """A name that is nowhere on this page, not even below the fold."""
        page = {c.label.casefold() for c in self.p.controls} | {c.word for c in self.p.controls}
        for _ in range(30):
            word = self.rng.choice(list(UI))
            name = self.rng.choice([UI[word][self.p.lang], self.rng.choice(THINGS[self.p.split])])
            if name.casefold() not in page and word not in page and name.casefold() not in self.p.body.casefold():
                return name
        raise NotHere

    def missing(self) -> dict[str, Any]:
        name = self.absent()
        return self.ask("ask", self.phrase("tap", f'"{name}"' if self.rng.random() < .5 else name), f'I cannot find "{name}".')

    def unclear(self) -> dict[str, Any]:
        c = self.choose("button")
        same = [d for d in self.twins(c) if d.id in self.free]
        if len(same) < 2:
            raise NotHere
        return self.ask("ask", self.phrase("tap", self.label(c)), f'{len(same)} things fit "{c.label}". Which one?')

    def vague(self) -> dict[str, Any]:
        return self.ask("ask", self.phrase("vague"), "I do not know which one you mean.")

    def covered(self) -> dict[str, Any]:
        found = [c for c in self.p.controls if c.id in self.box and c.id not in self.free and not c.disabled]
        if not self.p.popup or not found:
            raise NotHere
        c = self.rng.choice(found)
        return self.ask("ask", self.phrase("tap", self.name_of(c)), f'A popup is in the way: "{self.p.popup}".')

    def greyed(self) -> dict[str, Any]:
        found = [c for c in self.p.controls if c.disabled and c.id in self.free]
        if not found:
            raise NotHere
        return self.ask("ask", self.phrase("tap", self.name_of(found[0])), f'"{found[0].label}" is greyed out.')

    def goto(self) -> dict[str, Any]:
        site = self.rng.choice(SITES[self.p.split])
        did = self.rng.random() < .3
        return self.example("done" if did else "open", self.phrase("goto", site), Action("done") if did else Action("open", text=site),
                            history=[Action("open", text=site)] if did else None)

    def key(self) -> dict[str, Any]:
        key = self.rng.choice(KEYS)
        did = self.rng.random() < .3
        return self.example("done" if did else "key", self.phrase("key", self.rng.choice([str.lower, str.title])(key.replace("_", " "))),
                            Action("done") if did else Action("key", text=key), history=[Action("key", text=key)] if did else None)

    def wait(self) -> dict[str, Any]:
        return self.example("wait" if self.p.busy else "already", self.phrase("wait"),
                            Action("wait", ms=1000) if self.p.busy else Action("done"),
                            history=[Action("wait", ms=1000)] if self.rng.random() < .3 else None)

    def other_press(self) -> dict[str, Any]:
        c = self.choose("listitem", "icon", "file")
        say, action = self.rng.choice([("long", "long_press")] if self.p.phone else [("double", "double_tap"), ("right", "right_click")])
        return self.hit("tap", self.phrase(say, self.name_of(c)), c, action)

    def slide(self) -> dict[str, Any]:
        c = self.choose("slider")
        x1, y1, x2, y2 = self.box[c.id]
        knob = self.browser.evaluate("""k => { const r = document.querySelector(`[data-k="${k}"] u`).getBoundingClientRect();
            return [r.left / innerWidth, r.top / innerHeight, r.right / innerWidth, r.bottom / innerHeight].map(v => v * 1000) }""", c.id)
        most = self.rng.random() < .5
        y, x = (y1 + y2) // 2, round((knob[0] + knob[2]) / 2)
        edge = (x2 - (x2 - x1) // 12, max(0, y1 - 40), 1000, y2 + 40) if most else (0, max(0, y1 - 40), x1 + (x2 - x1) // 12, y2 + 40)
        start = (math.ceil(knob[0]), math.ceil(knob[1]), math.floor(knob[2]), math.floor(knob[3]))
        return self.example("drag", self.phrase("drag_max" if most else "drag_min", self.label(c, noun_ok=False)),
                            Action("drag", x=x, y=y, x2=x2 if most else x1, y2=y), [start, edge], target=c.id)

    def swipe(self) -> dict[str, Any]:
        if not self.p.phone:
            raise NotHere
        c = self.choose("listitem")
        x1, y1, x2, y2 = self.box[c.id]
        y, wide = (y1 + y2) // 2, x2 - x1
        return self.example("drag", self.phrase("swipe", self.name_of(c)),
                            Action("drag", x=x1 + wide * 8 // 10, y=y, x2=x1 + wide * 2 // 10, y2=y),
                            [(x1 + wide // 2, y1, x2, y2), (0, max(0, y1 - 60), x1 + wide * 4 // 10, y2 + 60)], target=c.id)


KINDS = {"tap": 42, "switch": 8, "type": 24, "type_here": 16, "finished": 8, "missing": 7, "unclear": 5, "vague": 1, "greyed": 4, "covered": 3,
         "scroll": 11, "goto": 2, "key": 2, "wait": 1, "other_press": 5, "slide": 20, "swipe": 5}   # how often each is tried


def one_page(browser: Any, folder: Path, split: str, seed: int, index: int) -> list[dict[str, Any]]:
    rng = random.Random(f"{seed}/{split}/{index}")
    layouts = UNSEEN if split == "unseen" else SCREENS
    name = rng.choices(list(layouts), [1 if n == "loading" else 4 for n in layouts])[0]
    fits = layouts[name][1]
    phone = fits == "phone" or (fits == "any" and rng.random() < .6)
    width, height, scale = rng.choice(PHONES if phone else WIDE)
    dark, popup = rng.random() < .45, name not in ("loading", "homescreen") and rng.random() < .16
    page, text = build(name, rng, rng.choice(LANGS), "train" if split == "train" else "eval", phone, dark, popup)
    view = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=scale, offline=True)
    try:
        view.set_content(text, wait_until="load")
        m = Maker(page, view.evaluate(MEASURE), view, folder, f"{split}-{index:06d}", rng.randint(60, 92))
        weights = dict(KINDS)
        if popup:
            weights["covered"] = 40
        if page.busy:
            weights = {"wait": 5, "missing": 1, "finished": 1}
        out: list[dict[str, Any]] = []
        while weights and len(out) < PER_PAGE:
            kind = rng.choices(list(weights), list(weights.values()))[0]
            try:
                ex = getattr(m, kind)()
            except NotHere:
                del weights[kind]
                continue
            if kind != "tap":
                del weights[kind]                                 # at most one of the rarer kinds per page
            if any(ex["step"] == e["step"] and ex["history"] == e["history"] for e in out):
                break
            out.append(ex | {"id": f"{split}-{index:06d}-{len(out)}", "layout": name, "dark": dark, "popup": popup,
                             "width": round(width * scale), "height": round(height * scale)})
            if kind in ("type", "type_here"):                     # these change what the page shows
                break
        return out
    finally:
        view.close()


def chromium() -> str | None:
    own = os.environ.get("SKYDIVE_CHROMIUM") or "/opt/pw-browsers/chromium"
    return own if Path(own).exists() else None


def work(job: tuple[str, str, int, list[int]]) -> list[dict[str, Any]]:
    from playwright.sync_api import sync_playwright
    folder, split, seed, pages = job
    with sync_playwright() as pw:
        # the pages need no network, so the browser gets none
        browser = pw.chromium.launch(executable_path=chromium(), args=["--host-resolver-rules=MAP * ~NOTFOUND"])
        return [e for i in pages for e in one_page(browser, Path(folder), split, seed, i)]


def make(out: Path, counts: dict[str, int], seed: int = 1, workers: int | None = None) -> dict[str, Any]:
    (out / "images").mkdir(parents=True, exist_ok=True)
    workers = workers or os.cpu_count() or 1
    report: dict[str, Any] = {"seed": seed}
    with ProcessPoolExecutor(workers) as pool:
        for split, count in counts.items():
            pages = range(math.ceil(count / (PER_PAGE - .5)))
            jobs = [(str(out), split, seed, list(pages[i:i + 25])) for i in range(0, len(pages), 25)]
            examples = [e for part in pool.map(work, jobs) for e in part][:count]
            text = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in examples)
            (out / f"{split}.jsonl").write_text(text, encoding="utf-8")
            report[split] = {"examples": len(examples), "sha256": hashlib.sha256(text.encode()).hexdigest(),
                             **{by: dict(Counter(e[by] for e in examples).most_common()) for by in ("kind", "layout", "lang", "say")}}
    (out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def add_extra(out: Path, extra: Path) -> int:
    """Append the owner's own examples to the training set."""
    from skydive.pilot.prompt import parse
    rows = load(extra)
    with open(out / "train.jsonl", "a", encoding="utf-8") as f:
        for i, e in enumerate(rows):
            parse(json.dumps(e["answer"]))                        # refuse answers the pilot could never give
            name = f"images/extra-{i:06d}.jpg"
            shutil.copyfile(extra.parent / e["image"], out / name)
            f.write(json.dumps({"kind": "extra", "layout": "extra", "history": [], "controls": [], "on": [], "avoid": []}
                               | e | {"image": name, "id": f"extra-{i:06d}"}, ensure_ascii=False) + "\n")
    return len(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--train", type=int, default=6000)
    ap.add_argument("--eval", type=int, default=400, help="examples in each of the two test sets")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--workers", type=int)
    ap.add_argument("--extra", type=Path)
    a = ap.parse_args()
    done = make(a.out, {"train": a.train, "valid": a.eval // 2, "eval": a.eval, "unseen": a.eval}, a.seed, a.workers)
    if a.extra:
        done["extra"] = add_extra(a.out, a.extra)
    print(json.dumps(done, indent=1))
