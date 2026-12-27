"""The training code: the made-up screens, the learning rule, the comparison with the real server, and one small run
from the first stage to the last. Needs torch, numpy and Chromium; two tests also need SKYDIVE_LLAMA_SERVER."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

torch = pytest.importorskip("torch")
np = pytest.importorskip("numpy")

from skydive.pilot.patch import apply_patch  # noqa: E402
from skydive.pilot.prompt import check_against_step, parse, to_json  # noqa: E402
from skydive.types import Action  # noqa: E402
from train.export import export, prove  # noqa: E402
from train.gguf_file import PQ2_0, Gguf  # noqa: E402
from train.make_tiny import make as make_tiny  # noqa: E402
from train.model import Bonsai  # noqa: E402
from train.ternary import Rule, TernaryLinear, pack, unpack  # noqa: E402


# --- the weights ---

def layer(rule: Rule, rows: int = 8, cols: int = 64) -> TernaryLinear:
    torch.manual_seed(0)
    codes = pack(torch.randint(-1, 2, (rows, cols), dtype=torch.int8))
    return TernaryLinear("x", codes, torch.full((rows, 1), 0.1), rule=rule)


def test_codes_go_there_and_back():
    w = torch.randint(-1, 2, (6, 128), dtype=torch.int8)
    assert torch.equal(unpack(pack(w)), w)


def test_a_weight_moves_one_step_against_the_gradient_and_stays_ternary():
    x = layer(Rule(threshold=4, vote=1, leak=0))
    before = unpack(x.codes)
    grad = torch.ones(8, 64)
    for step in range(3):
        x.vote(grad)
        assert torch.equal(unpack(x.codes), before), "moved before the threshold"
    x.vote(grad)
    assert torch.equal(unpack(x.codes), (before - 1).clamp(-1, 1))
    assert not x.counter.any(), "the counter starts again after a move"
    for _ in range(40):
        x.vote(torch.randn(8, 64))
    assert set(unpack(x.codes).unique().tolist()) <= {-1, 0, 1}


def test_a_broken_gradient_changes_nothing():
    x = layer(Rule(threshold=1, vote=1))
    before = x.codes.clone()
    with pytest.raises(FloatingPointError):
        x.vote(torch.full((8, 64), float("nan")))
    assert torch.equal(x.codes, before)


def test_learning_lowers_the_loss():
    x, rng = layer(Rule(threshold=6, vote=1, leak=0), 4, 64), torch.Generator().manual_seed(1)
    goal = torch.randint(-1, 2, (4, 64), generator=rng).float() * 0.1
    x.learning, losses = True, []
    for _ in range(300):
        data = torch.randn(32, 64, generator=rng)
        loss = (x(data.requires_grad_()) - data.detach() @ goal.t()).pow(2).mean()
        loss.backward()
        losses.append(loss.item())
    assert sum(losses[-20:]) < 0.3 * sum(losses[:20])


# --- the file that comes out ---

def test_only_ternary_codes_change_in_the_file(tiny, tmp_path):
    base, new = tiny / "tiny.gguf", tmp_path / "new.gguf"
    net = Bonsai(base)
    codes = {name: c.numpy().copy() for name, c in net.codes().items()}
    first = next(iter(codes))
    codes[first][0, 0] ^= 1 if codes[first][0, 0] & 3 != 2 else 2
    export(base, codes, new)
    proof = prove(base, new)
    assert (proof["anything_else"], proof["scales_changed"], proof["changed_weights"]) == (0, 0, 1)

    whole = bytearray(new.read_bytes())
    t = Gguf(base).tensors["output_norm.weight"]
    whole[t.offset] ^= 1
    (tmp_path / "bad.gguf").write_bytes(whole)
    with pytest.raises(AssertionError, match="output_norm"):
        prove(base, tmp_path / "bad.gguf")


# --- the screens ---

@pytest.fixture(scope="module")
def screens(tmp_path_factory):
    pytest.importorskip("playwright")
    from train.make_data import chromium, make
    if not chromium():
        pytest.skip("Chromium was not found")
    out = tmp_path_factory.mktemp("screens")
    make(out, {"train": 45, "valid": 12, "eval": 12, "unseen": 12}, seed=3, workers=3)
    return out


def test_every_answer_is_one_the_pilot_may_give(screens):
    from train.evaluate import judge
    from train.make_data import load
    kinds = set()
    for split in ("train", "valid", "eval", "unseen"):
        for e in load(screens / f"{split}.jsonl"):
            answer = Action(**e["answer"])
            assert parse(to_json(answer)) == answer
            check_against_step(answer, e["step"])              # nothing to type that is not in the step
            assert judge(e, answer) == "right", e["id"]        # the answer lies inside its own target
            kinds.add(answer.action)
    assert {"tap", "ask"} <= kinds and len(kinds) >= 5


def test_the_unseen_layouts_are_really_unseen(screens):
    from train.make_data import load
    known = {e["layout"] for split in ("train", "valid", "eval") for e in load(screens / f"{split}.jsonl")}
    assert not known & {e["layout"] for e in load(screens / "unseen.jsonl")}


# --- with the real server ---

def test_the_training_code_sees_what_the_server_sees(real_server, screens, tmp_path):
    """The same weights once as 2-bit file for PyTorch and once as floats for the server, which then rounds nothing.
    So a small mistake (wrong order of the picture, rows and columns mixed up) shows up clearly."""
    from train.check import compare, full_match, other_picture, require_match
    from train.make_data import load
    from train.server import Server
    from train.vision import Vision
    two_bit, _ = make_tiny(tmp_path / "q")
    floats, images = make_tiny(tmp_path / "f", as_float=True)
    with Server(real_server, floats, images, tmp_path / "log", port=8296, tokens=64, dump=tmp_path / "picture.bin") as s:
        net, eyes = Bonsai(two_bit), Vision(images, tokens=64)
        rows = load(screens / "valid.jsonl")
        jpeg = (screens / next(e["image"] for e in rows if e["width"] < e["height"])).read_bytes()
        r = full_match(s, net, eyes, jpeg, "Step: tap Save")
        assert r["mean_gap"] < 0.001 and r["same_choice"] == 1 and r["picture"] > 0.99
        assert r["wrong_gap"] > 20 * r["mean_gap"] and r["scrambled"] < 0.5
        require_match([r])

        def gap(change):
            return compare(s.url, net, lambda j: change(*eyes(j)), jpeg, "Step: tap Save")["mean_gap"]
        assert gap(lambda x, grid: (x.flip(0), grid)) > 5 * r["mean_gap"]
        assert gap(lambda x, grid: (x, grid[::-1])) > 5 * r["mean_gap"]

        blind = Vision(images, tokens=64)                      # a picture part that sees something else must be noticed
        blind.prepare = lambda j, real=blind.prepare: real(other_picture(j))
        with pytest.raises(SystemExit, match="does not reproduce"):
            require_match([full_match(s, net, blind, jpeg, "Step: tap Save")])


def test_the_whole_run_and_going_on_after_a_break(real_server, tmp_path, capsys, monkeypatch):
    from train.run import main
    base = tmp_path / "base"
    model, images = make_tiny(base, pack=PQ2_0)
    model.rename(base / "tiny-PQ2_0.gguf")
    shutil.copy(base / "tiny-PQ2_0.gguf", base / "tiny-Q2_0.gguf")       # the slower packing is there too, but not taken
    out, cache = tmp_path / "out", tmp_path / "cache"

    def stage(*names, into=out, inputs=tmp_path / "none", epochs="1"):
        for name in names:
            main([name, "--cpu", "--out", str(into), "--cache", str(cache), "--inputs", str(inputs), "--base-dir", str(base),
                  "--train", "24", "--eval", "8", "--image-tokens", "64", "--threshold", "4", "--vote", "1", "--min-steps", "4",
                  "--check-every", "12", "--check-count", "4", "--disk", "0.5", "--max-gap", "0.15", "--epochs", epochs, "--hours", "0.2"])
    stage("check", "base", "data", "match", "before", "learn", "export", "after", "report")
    said = capsys.readouterr().out
    assert json.loads((out / "base.json").read_text())["model"]["name"] == "tiny-PQ2_0.gguf"
    assert json.loads((out / "proof.json").read_text())["anything_else"] == 0
    assert "Better than the untouched model" in said and "All test screens are made up" in said
    apply_patch(base / "tiny-PQ2_0.gguf", out / "pilot.skypatch", tmp_path / "again.gguf")
    assert (tmp_path / "again.gguf").read_bytes() == (out / "pilot.gguf").read_bytes()

    # A new Kaggle session: the folder is empty, the old output is one of the inputs.
    (tmp_path / "inputs").mkdir()
    out.rename(tmp_path / "inputs" / "run")
    stage("base", "learn", into=tmp_path / "second", inputs=tmp_path / "inputs", epochs="2")
    said = capsys.readouterr().out
    assert "Going on at step 24" in said and json.loads((tmp_path / "second" / "training.json").read_text())["step"] == 48


def test_the_notebook_uses_the_same_picture_size_as_the_hub():
    """Training and the hub must scale screenshots alike. The notebook has its own copy of the number."""
    from skydive.pilot.prompt import IMAGE_TOKENS

    cells = json.loads((Path(__file__).parents[2] / "train" / "skydive_pilot_kaggle.ipynb").read_text(encoding="utf-8"))["cells"]
    code = "\n".join("".join(c["source"]) for c in cells if c["cell_type"] == "code")
    assert re.findall(r"^IMAGE_TOKENS = (\d+)", code, re.M) == [str(IMAGE_TOKENS)]
    assert '"--image-tokens", IMAGE_TOKENS' in code
