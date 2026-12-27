"""Does the PyTorch model compute the same thing as llama-server, image included? If not, training is pointless."""
from __future__ import annotations

import base64
import io
import math
from pathlib import Path

import httpx
import numpy as np
import torch
from PIL import Image, ImageOps

from skydive.pilot.llama import messages
from train.encode import Encoder
from train.model import Bonsai
from train.server import Stop
from train.vision import Vision


@torch.no_grad()
def compare(url: str, model: Bonsai, vision: Vision, jpeg: bytes, user_text: str, n: int = 24, swap: bytes | None = None) -> dict[str, float]:
    """swap: the PyTorch model gets this picture instead, to see that the check notices it. Let the server write n tokens, then ask the PyTorch model how likely it finds each of them.
    The grammar keeps the text plain ASCII: the server leaves half characters out of its token list."""
    image = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    r = httpx.post(url + "/v1/chat/completions", timeout=600, trust_env=False, json={
        "messages": messages(image, user_text), "temperature": 0, "max_tokens": n, "logprobs": True,
        "top_logprobs": 5, "chat_template_kwargs": {"enable_thinking": False},
        "grammar": "root ::= [ -~]{%d}" % (4 * n)}).raise_for_status().json()
    wrote = r["choices"][0]["logprobs"]["content"]
    ids = [t["id"] for t in wrote]
    enc = Encoder(url)(user_text, "")
    after = enc.after[:-enc.n_answer] + ids
    features, grid = vision(swap or jpeg)
    expected = len(enc.before) + len(features) + len(after) - len(ids)
    if r["usage"]["prompt_tokens"] != expected:
        raise Stop(f"the server counts {r['usage']['prompt_tokens']} prompt tokens, the training code {expected}")
    dev = model.device
    h = model(torch.tensor(enc.before, device=dev), features, grid, torch.tensor(after, device=dev))
    ours = torch.log_softmax(model.logits(h[-len(ids) - 1:-1]), -1)
    gap = same = 0.0
    for row, t in zip(ours, wrote):
        gap += abs(float(row[t["id"]]) - t["logprob"])
        same += int(row.argmax()) == t["top_logprobs"][0]["id"]
    return {"mean_gap": gap / len(ids), "same_choice": same / len(ids), "image_tokens": len(features),
            "chance_level": math.log(model.vocab)}


def other_picture(jpeg: bytes) -> bytes:
    """A picture of the same size that shows something else."""
    out = io.BytesIO()
    ImageOps.flip(ImageOps.invert(Image.open(io.BytesIO(jpeg)).convert("RGB"))).save(out, "JPEG", quality=90)
    return out.getvalue()


def picture_likeness(dump: Path, vision: Vision, jpeg: bytes) -> dict[str, float]:
    """Compare the picture values themselves. The server has written its own into `dump` for its last picture (compare asks for it).
    1 is the same. The other picture shows how different two pictures are at all."""
    raw = dump.read_bytes()
    count, width = np.frombuffer(raw[:8], np.int32)
    theirs = torch.from_numpy(np.frombuffer(raw[8:], np.float32).reshape(count, width).copy())

    def like(features: torch.Tensor) -> float:
        if len(features) != count:
            raise Stop(f"the server makes {count} tokens of a picture, the training code {len(features)}")
        middle = theirs.mean(0)                                 # without what all places have in common
        return torch.cosine_similarity(features.float().cpu() - middle, theirs - middle, -1).mean().item()
    ours = vision(jpeg)[0]
    return {"picture": like(ours), "scrambled": like(ours.flip(0)), "other_picture": like(vision(other_picture(jpeg))[0])}


def require_match(results: list[dict[str, float]], max_gap: float = 0.05, min_same: float = 0.9, min_picture: float = 0.9) -> None:
    """Measured with the real 2B on a processor: gap 0.009, same choice 99%, likeness 0.96 to 0.99. The likeness is not 1 because the
    server rounds while it computes: with the maker's unrounded picture file it is 0.995. A wrong picture gets 0.2 or less.
    A tiny random model comes to a gap of 0.03 to 0.09 with 2-bit files, and to 0.0002 when the server does not round."""
    mean = {k: sum(r[k] for r in results) / len(results) for k in results[0]}
    print(f"PyTorch against llama-server on {len(results)} screenshots: mean gap {mean['mean_gap']:.4f}, same choice {mean['same_choice']:.0%}")
    print(f"  with a wrong picture the gap is {mean['wrong_gap']:.4f}")
    print(f"  picture values: likeness {mean['picture']:.4f} (scrambled {mean['scrambled']:.2f}, another picture {mean['other_picture']:.2f}, same is 1)")
    if mean["mean_gap"] > max_gap or mean["same_choice"] < min_same or mean["picture"] < min_picture or mean["wrong_gap"] <= mean["mean_gap"]:
        raise Stop("the training code does not reproduce this model. No GPU time is spent on it. "
                   "The model file or llama.cpp has probably changed since this was written.")


def full_match(server, model: Bonsai, vision: Vision, jpeg: bytes, text: str) -> dict[str, float]:
    """Everything require_match wants to know about one screenshot. The server must have been started with a dump file."""
    result = compare(server.url, model, vision, jpeg, text)
    result |= picture_likeness(server.dump, vision, jpeg)
    return result | {"wrong_gap": compare(server.url, model, vision, jpeg, text, swap=other_picture(jpeg))["mean_gap"]}
