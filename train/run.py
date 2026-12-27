"""The whole training run, one stage after the other. The Kaggle notebook only calls this.

    python -m train.run check | base | data | match | before | learn | export | after | report

Every stage can be started again. Finished work is found and not repeated. If something is not as expected,
a stage stops with a message instead of using up GPU time.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

import httpx

from skydive.pilot.patch import sha256
from skydive.pilot.prompt import IMAGE_TOKENS
from train.server import Server, Stop, fetch, get_server

REPO = "prism-ml/Ternary-Bonsai-2-2B-gguf"
REVISION = "a6032a5089ac27e96be3a80c7b42d1ad0bd89887"   # the version the match check was tried with
HUB = "https://huggingface.co"
INPUTS = Path("/kaggle/input")          # where Kaggle shows files of earlier runs
SPLITS = ("valid", "eval", "unseen")


class Run:
    def __init__(self, a: argparse.Namespace):
        self.a, self.out, self.cache = a, a.out, a.cache
        self.data = self.cache / "data"
        self.out.mkdir(parents=True, exist_ok=True)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.bring_back()
        import torch
        self.gpu = torch.cuda.is_available() and not a.cpu
        self.device = "cuda" if self.gpu else "cpu"

    # ---- small helpers
    def bring_back(self) -> None:
        """If this folder is new, look for the output of an earlier session among the notebook's inputs."""
        if (self.out / "state" / "last.pt").exists() or not self.a.inputs.exists():
            return
        found = sorted(self.a.inputs.glob("**/state/last.pt"), key=lambda p: p.stat().st_mtime)
        if found:
            print(f"Found an earlier session in {found[-1].parent.parent}. Going on from there.")
            shutil.copytree(found[-1].parent.parent, self.out, dirs_exist_ok=True)

    def read(self, name: str) -> Any:
        path = self.out / name
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def write(self, name: str, value: Any) -> None:
        part = self.out / (name + ".part")
        part.write_text(json.dumps(value, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(part, self.out / name)

    def files(self) -> tuple[Path, Path, dict[str, Any]]:
        info = self.read("base.json")
        folder = self.a.base_dir or self.cache / "base"
        if not info or not all((folder / info[k]["name"]).exists() for k in ("model", "images")):
            raise Stop("the base model is not here yet. Run the stage 'base' first.")
        return folder / info["model"]["name"], folder / info["images"]["name"], info

    def server(self, model: Path, images: Path, slots: int = 1, dump: Path | None = None) -> Server:
        binary, gpu = get_server(self.cache / "llama", self.gpu)
        return Server(binary, model, images, self.cache / "llama-server.log", gpu=gpu, slots=slots, tokens=self.a.image_tokens, dump=dump)

    def data_id(self) -> str:
        report = self.data / "report.json"
        if not report.exists():
            raise Stop("the screens are not made yet. Run the stage 'data' first.")
        r = json.loads(report.read_text())
        return "/".join(r[s]["sha256"][:12] for s in ("train", *SPLITS))

    # ---- stages
    def check(self) -> None:
        import torch
        print(f"PyTorch {torch.__version__}, CUDA {torch.version.cuda}, {os.cpu_count()} processor cores")
        if not self.gpu and not self.a.cpu:
            raise Stop("no GPU. In the Kaggle settings of this notebook choose the accelerator GPU T4 x2, then run it again.")
        if self.gpu:
            card = torch.cuda.get_device_properties(0)
            print(f"{torch.cuda.device_count()} x {card.name}, {card.total_memory / 2**30:.1f} GB")
            try:                                                # an old card can be there and still not work
                x = torch.randn(64, 64, device="cuda").half()
                ok = torch.isfinite((x @ x).float()).all().item()
            except RuntimeError as e:
                raise Stop(f"this GPU does not work with the installed PyTorch: {e}") from e
            if not ok or card.total_memory < 12 * 2**30:
                raise Stop("this GPU is too small. 12 GB or more are needed; the GPU T4 has 15.")
        free = {p: shutil.disk_usage(p).free / 2**30 for p in (self.out, self.cache)}
        print(", ".join(f"{v:.0f} GB free in {k}" for k, v in free.items()))
        if min(free.values()) < self.a.disk:
            raise Stop(f"less than {self.a.disk} GB of disk space left")
        binary, gpu = get_server(self.cache / "llama", self.gpu)
        print(f"llama-server runs, with{'' if gpu else 'out'} GPU: {binary}")
        if self.gpu and not gpu:
            print(f"Note: only the processor build of llama-server runs here, so only {self.a.slow_eval} screens per set are tested.")

    def base(self) -> None:
        """Download the untouched model. The hashes come from its page."""
        folder, known = self.a.base_dir, self.read("base.json")
        if folder:
            names, sizes, revision = [p.name for p in folder.iterdir()], {}, "local"
        else:
            folder = self.cache / "base"
            revision = known["revision"] if known else REVISION   # stay on the same version after a restart
            try:
                r = httpx.get(f"{self.a.hub}/api/models/{REPO}/revision/{revision}?blobs=true", timeout=60, follow_redirects=True)
                r.raise_for_status()
                listing = r.json()
                sizes = {f["rfilename"]: (f.get("lfs") or {}).get("sha256") for f in listing["siblings"]}
                names, revision = list(sizes), listing["sha"]
            except (httpx.HTTPError, ValueError, KeyError) as e:
                raise Stop(f"the model page {REPO} could not be read ({type(e).__name__}). Is internet switched on in the "
                           "notebook settings? The model may also have moved.") from e
        # Both packings hold the same weights. PQ2_0 runs about five times faster on a processor, so it comes first.
        pack = "pq2_0" if any("pq2_0" in n.lower() for n in names) else "q2_0"
        chosen = {"model": choose(names, lambda n: "mmproj" not in n and "mtp" not in n and pack in n),
                  "images": choose(names, lambda n: "mmproj" in n and ("q8_0" in n or self.a.base_dir is not None))}
        info: dict[str, Any] = {"repo": REPO, "revision": revision}
        folder.mkdir(parents=True, exist_ok=True)
        for part, name in chosen.items():
            path = folder / Path(name).name
            if not path.exists():
                print(f"Downloading {name}")
                fetch(f"{self.a.hub}/{REPO}/resolve/{revision}/{name}", path, sizes.get(name))
            info[part] = {"name": path.name, "sha256": sha256(path), "bytes": path.stat().st_size}
        if known and known["model"]["sha256"] != info["model"]["sha256"]:
            raise Stop("this is not the base file the earlier session used")
        self.write("base.json", info)
        print(json.dumps(info, indent=1))

    def make_screens(self) -> None:
        from train.make_data import add_extra, make
        counts = {"train": self.a.train, "valid": self.a.eval // 2, "eval": self.a.eval, "unseen": self.a.eval}
        report = self.data / "report.json"
        if report.exists():
            old = json.loads(report.read_text())
            if old["seed"] == self.a.seed and all(old.get(k, {}).get("examples") == v for k, v in counts.items()):
                return print("The screens are there already.")
            shutil.rmtree(self.data)
        started = time.time()
        made = make(self.data, counts, self.a.seed)
        for split, count in counts.items():
            if made[split]["examples"] != count:
                raise Stop(f"only {made[split]['examples']} of {count} examples were made for {split}")
        if self.a.extra:
            print(f"{add_extra(self.data, self.a.extra)} own examples added")
        print(f"{sum(counts.values())} examples in {time.time() - started:.0f} seconds")

    def match(self) -> None:
        """Compare the PyTorch model with the real server before spending time on it."""
        from train.check import full_match, require_match
        from train.make_data import load
        from train.model import Bonsai
        from train.vision import Vision
        model, images, _ = self.files()
        examples = load(self.data / "valid.jsonl")
        examples = [next(e for e in examples if (e["width"] > e["height"]) == wide) for wide in (False, True)] + examples[-2:]
        with self.server(model, images, dump=self.cache / "picture.bin") as s:
            net, eyes = Bonsai(model, self.device), Vision(images, self.device, self.a.image_tokens)
            require_match([full_match(s, net, eyes, (self.data / e["image"]).read_bytes(), f"Step: {e['step']}")
                           for e in examples], self.a.max_gap)

    def score(self, model: Path, images: Path, name: str) -> None:
        from skydive.pilot.llama import LlamaPilot
        from train.evaluate import run
        from train.make_data import load
        slow = self.gpu and not get_server(self.cache / "llama", True)[1]       # do not spend the GPU session on waiting
        me = {"model": sha256(model), "data": self.data_id(), "limit": self.a.slow_eval if slow else None,
              "image_tokens": self.a.image_tokens}
        old = self.read(f"{name}.json")
        if old and old["about"] == me:
            return print(f"The test results of {name} are there already.")
        slots = 4 if self.gpu else 2
        with self.server(model, images, slots) as s:
            pilot = LlamaPilot(f"{s.url}?min_confidence=0&timeout=600")
            rows = {split: asyncio.run(run(pilot, load(self.data / f"{split}.jsonl")[: me["limit"]], self.data, slots))
                    for split in SPLITS}
        self.write(f"{name}.json", {"about": me, "rows": rows})

    def before(self) -> None:
        model, images, _ = self.files()
        self.score(model, images, "untouched")

    def learn(self) -> None:
        from train.encode import Encoder
        from train.learn import Learner, Plan, Rule, prepare
        from train.model import Bonsai
        from train.vision import Vision
        a, (model, images, info) = self.a, self.files()
        self.data_id()
        with self.server(model, images) as s:                   # only for the chat format and the tokenizer
            encoder = Encoder(s.url)
            sets = [prepare(self.data, "train", encoder), prepare(self.data, "valid", encoder, a.check_count)]
        net = Bonsai(model, self.device, Rule(a.threshold, a.vote, a.leak))
        plan = Plan(a.hours, a.epochs, a.seed, a.check_every, a.check_count, a.patience, a.save_minutes, a.min_steps)
        learner = Learner(net, Vision(images, self.device, a.image_tokens), *sets, self.out / "state", info["model"]["sha256"], plan)
        why = learner.run()
        self.write("training.json", {"ended": why, "step": learner.step, "of": plan.epochs * len(sets[0]), "best_step": learner.best_step,
                                     "loss_before": learner.start, "loss_best": learner.best, "log": learner.log,
                                     "plan": vars(plan), "rule": vars(net.rule)})
        print({"time": "The time for this session is used up. Run the notebook again later to go on.",
               "finished": "All steps are done.",
               "no more progress": "The validation loss does not get better any more, so it stopped early."}[why])

    def export(self) -> None:
        from train.export import export, make_patch, prove
        from train.learn import restore
        model, _, info = self.files()
        path = self.out / "state" / "best.pt"
        if not path.exists():
            raise Stop("there is no trained state yet. Run the stage 'learn' first.")
        best = restore(path)
        if best["base_sha256"] != info["model"]["sha256"]:
            raise Stop("the trained state belongs to another base file")
        if best["step"] == 0:
            raise Stop("training has not made the model better on the validation screens, so there is nothing to export")
        new = self.out / "pilot.gguf"
        export(model, {k: v.numpy() for k, v in best["codes"].items()}, new)
        proof = prove(model, new)                               # raises if any weight is not -1, 0 or +1 times its scale
        print("Proof, read back from the files:", json.dumps(proof, indent=1))
        if not proof["changed_weights"]:
            raise Stop("no weight has changed yet: too few steps")
        patch = make_patch(model, new, self.out / "pilot.skypatch", f"step {best['step']}")
        self.write("proof.json", proof | {"step": best["step"], "patch": patch})
        print(f"Wrote {new} and the small patch {self.out / 'pilot.skypatch'} ({(self.out / 'pilot.skypatch').stat().st_size} bytes)")

    def after(self) -> None:
        _, images, _ = self.files()
        new = self.out / "pilot.gguf"
        if not new.exists():
            raise Stop("there is no trained model yet. Run the stage 'export' first.")
        self.score(new, images, "trained")

    def report(self) -> None:
        from skydive.pilot import make_pilot
        from train.evaluate import best_threshold, groups, run, summary, table
        from train.make_data import load
        results = {n: self.read(f"{n}.json") for n in ("untouched", "trained")}
        if not all(results.values()):
            raise Stop("both test runs are needed first: the stages 'before' and 'after'")
        if len({(r["about"]["data"], r["about"]["limit"], r["about"].get("image_tokens")) for r in results.values()}) != 1:
            raise Stop("the two models were tested on different screens or with different picture sizes. Run the stages 'before' and 'after' again.")
        if results["trained"]["about"]["model"] != sha256(self.out / "pilot.gguf"):
            raise Stop("the trained model has changed since its test. Run the stage 'after' again.")
        # how sure is sure enough: decided on the validation screens, never on the two test sets
        sure = {n: best_threshold(r["rows"]["valid"]) for n, r in results.items()}
        full: dict[str, Any] = {"min_confidence": sure}
        text = []
        for split, title in (("eval", "layouts it knows, new content"), ("unseen", "layouts it has never seen")):
            columns = {n: summary(r["rows"][split], sure[n]) for n, r in results.items()}
            text.append(f"{split}: {title}\n{table(columns)}")
            tested = {x["id"] for x in results["trained"]["rows"][split]}
            with_list = [e for e in load(self.data / f"{split}.jsonl") if e["controls"] and e["id"] in tested]
            listed = {e["id"] for e in with_list}
            rules = asyncio.run(run(make_pilot("fake"), with_list, self.data, say=lambda _: None))
            same = {"rules, no model": summary(rules)} | {
                n: summary([x for x in r["rows"][split] if x["id"] in listed], sure[n]) for n, r in results.items()}
            text.append(f"{split}, only screens that report their controls\n{table(same)}")
            full[split] = {"all": columns, "with_controls": same,
                           "parts": {n: groups(r["rows"][split], sure[n]) for n, r in results.items()}}
        old, new = (full["unseen"]["all"][n] for n in ("untouched", "trained"))
        better = (new["hit_rate"]["share"] > old["hit_rate"]["share"]
                  and new["wrong_actions"]["share"] <= max(0.02, old["wrong_actions"]["share"]))
        full["better_than_untouched"] = better
        text.append("Better than the untouched model on layouts it has never seen: " + ("yes" if better else "NO. Do not use this model."))
        text.append(f"Start the hub with: llama:http://127.0.0.1:8080?min_confidence={sure['trained']}")
        text.append("All test screens are made up. How well it does on real apps has to be tried on real apps.")
        self.write("report.json", full)
        (self.out / "report.txt").write_text("\n\n".join(text) + "\n", encoding="utf-8")
        print("\n\n".join(text))


def choose(names: list[str], fits) -> str:
    found = [n for n in names if n.lower().endswith(".gguf") and fits(Path(n).name.lower())]
    if len(found) != 1:
        raise Stop(f"expected one matching model file, found {found or 'none'}. The files there are:\n  " + "\n  ".join(sorted(names)))
    return found[0]


STAGES = {"check": Run.check, "base": Run.base, "data": Run.make_screens, "match": Run.match, "before": Run.before,
          "learn": Run.learn, "export": Run.export, "after": Run.after, "report": Run.report}


def options() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=[*STAGES, "all"])
    ap.add_argument("--out", type=Path, default=Path("/kaggle/working/run"), help="kept after the session")
    ap.add_argument("--cache", type=Path, default=Path("/tmp/skydive"), help="lost after the session")
    ap.add_argument("--inputs", type=Path, default=INPUTS, help="where the output of an earlier session may be")
    ap.add_argument("--base-dir", type=Path, help="use the two model files in this folder instead of downloading")
    ap.add_argument("--hub", default=HUB)
    ap.add_argument("--train", type=int, default=6000, help="training examples")
    ap.add_argument("--eval", type=int, default=400, help="examples in each of the two test sets")
    ap.add_argument("--slow-eval", type=int, default=40, help="examples per set if llama-server cannot use the GPU")
    ap.add_argument("--extra", type=Path, help="your own examples, see make_data.py")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--hours", type=float, default=7.0, help="training time in this session")
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--check-every", type=int, default=250)
    ap.add_argument("--check-count", type=int, default=96)
    ap.add_argument("--patience", type=int, default=10)
    ap.add_argument("--save-minutes", type=float, default=20)
    ap.add_argument("--min-steps", type=int, default=300)
    ap.add_argument("--threshold", type=float, default=32)
    ap.add_argument("--vote", type=float, default=0.1)
    ap.add_argument("--leak", type=float, default=0.003)
    ap.add_argument("--image-tokens", type=int, default=IMAGE_TOKENS)
    ap.add_argument("--max-gap", type=float, default=0.05,
                    help="match: how far the answers may be apart. Only a tiny random model needs more, because rounding hits it harder")
    ap.add_argument("--disk", type=float, default=8, help="GB that must be free")
    ap.add_argument("--cpu", action="store_true", help="run without a GPU, only for a rehearsal with a tiny model")
    return ap


def main(argv: list[str] | None = None) -> None:
    a = options().parse_args(argv)
    run = Run(a)
    for stage in STAGES if a.stage == "all" else [a.stage]:
        print(f"\n== {stage} ==", flush=True)
        try:
            STAGES[stage](run)
        except (OSError, ValueError, KeyError) as e:            # a file or a shape that is not what it should be
            raise Stop(f"stage {stage}: {type(e).__name__}: {e}") from e


if __name__ == "__main__":
    main()
