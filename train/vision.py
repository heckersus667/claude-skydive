"""The image encoder that ships with the model (the mmproj file), in PyTorch. It stays frozen.

Follows tools/mtmd/models/qwen3vl.cpp and the image preparation in tools/mtmd of PrismML's llama.cpp fork (MIT),
so training sees the same image features as the server produces later.
"""
from __future__ import annotations

import io
import math
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image

from skydive.pilot.prompt import IMAGE_TOKENS
from train.gguf_file import Gguf
from train.model import need
from train.ternary import matmul


def fit(width: int, height: int, tokens: int, unit: int = 32) -> tuple[int, int]:
    """The size the server scales an image to when min and max image tokens are both `tokens`."""
    area = tokens * unit * unit
    w, h = (max(unit, round(v / unit) * unit) for v in (width, height))
    if w * h > area:
        s = math.sqrt(height * width / area)
        w, h = (max(unit, math.floor(v / s / unit) * unit) for v in (width, height))
    elif w * h < area:
        s = math.sqrt(area / (height * width))
        w, h = (math.ceil(v * s / unit) * unit for v in (width, height))
    return w, h


class Vision:
    def __init__(self, path: str | Path, device: str = "cpu", tokens: int = IMAGE_TOKENS, half: bool | None = None):
        """half: keep the weights in half precision, yes on a GPU. Everything in between stays in full precision."""
        g = Gguf(path)
        self.device, self.tokens = torch.device(device), tokens
        half = self.device.type == "cuda" if half is None else half
        need(g.meta.get("clip.projector_type") == "qwen3vl_merger", f"image part {g.meta.get('clip.projector_type')!r}")
        need(not any(n.startswith("v.deepstack") for n in g.tensors), "extra image layers (deepstack)")
        m = {k.removeprefix("clip.vision."): v for k, v in g.meta.items()}
        self.depth, self.heads = int(m["block_count"]), int(m["attention.head_count"])
        self.patch, self.width = int(m["patch_size"]), int(m["embedding_length"])
        self.eps = float(m["attention.layer_norm_epsilon"])
        need(self.patch == 16 and int(m.get("spatial_merge_size", 2)) == 2, "another image patch size")
        self.mean, self.std = np.float32(m["image_mean"]), np.float32(m["image_std"])
        big = [n for n, t in g.tensors.items() if len(t.shape) == 2 and "embd" not in n]
        self.w = {n: torch.from_numpy(t.numpy()).to(self.device, torch.float16 if half and n in big else torch.float32)
                  for n, t in g.tensors.items()}
        self.w["patch"] = self.w.pop("v.patch_embd.weight") + self.w.pop("v.patch_embd.weight.1")   # still image: both
        side = math.isqrt(len(self.w["v.position_embd.weight"]))
        self.places = self.w.pop("v.position_embd.weight").float().view(1, side, side, -1).permute(0, 3, 1, 2)

    def prepare(self, jpeg: bytes) -> np.ndarray:
        """JPEG -> scaled and normalized [3, H, W]."""
        im = Image.open(io.BytesIO(jpeg)).convert("RGB")
        size = fit(*im.size, self.tokens)
        im = im.resize(size, Image.Resampling.BICUBIC) if size != im.size else im
        return ((np.asarray(im, np.float32) / 255 - self.mean) / self.std).transpose(2, 0, 1)

    def _norm(self, x: torch.Tensor, name: str) -> torch.Tensor:
        return F.layer_norm(x, x.shape[-1:], self.w[name + ".weight"], self.w[name + ".bias"], self.eps)

    def _linear(self, x: torch.Tensor, name: str) -> torch.Tensor:
        return matmul(x, self.w[name + ".weight"].t()) + self.w[name + ".bias"]

    def _mlp(self, x: torch.Tensor, first: str, second: str) -> torch.Tensor:
        return self._linear(F.gelu(self._linear(x, first), approximate="tanh"), second)

    @torch.no_grad()
    def __call__(self, jpeg: bytes) -> tuple[torch.Tensor, tuple[int, int]]:
        """Image features [rows * cols, width of the language model] and (rows, cols)."""
        pixels = torch.from_numpy(self.prepare(jpeg)).to(self.device)[None]
        rows, cols = pixels.shape[2] // self.patch, pixels.shape[3] // self.patch

        def pairs(x: torch.Tensor) -> torch.Tensor:
            """[C, rows, cols] -> [rows * cols, C] with each 2x2 square kept together."""
            c = x.shape[0]
            return x.view(c, rows // 2, 2, cols // 2, 2).permute(1, 3, 2, 4, 0).reshape(rows * cols, c)

        x = pairs(F.conv2d(pixels, self.w["patch"], stride=self.patch)[0]) + self.w["v.patch_embd.bias"]
        places = F.interpolate(self.places, (rows, cols), mode="bilinear", align_corners=True)[0]
        x = x + pairs(places)

        size = self.width // self.heads
        y = torch.arange(rows, device=self.device).view(1, -1, 1).expand(1, rows, cols)
        z = torch.arange(cols, device=self.device).view(1, 1, -1).expand(1, rows, cols)
        speed = 10000.0 ** (-torch.arange(0, size // 2, 2, device=self.device).float() / (size // 2))
        angle = torch.cat([pairs(y) * speed, pairs(z) * speed], -1).repeat(1, 2)
        cos, sin = angle.cos()[:, None], angle.sin()[:, None]

        def turn(q: torch.Tensor) -> torch.Tensor:
            a, b = q.chunk(2, -1)
            return q * cos + torch.cat([-b, a], -1) * sin

        for i in range(self.depth):
            p = f"v.blk.{i}."
            qkv = self._linear(self._norm(x, p + "ln1"), p + "attn_qkv")
            q, k, v = (t.view(-1, self.heads, size) for t in qkv.chunk(3, -1))
            a = F.scaled_dot_product_attention(*(t.transpose(0, 1)[None] for t in (turn(q), turn(k), v)))
            a = a[0].transpose(0, 1).reshape(-1, self.width)
            x = x + self._linear(a, p + "attn_out")
            x = x + self._mlp(self._norm(x, p + "ln2"), p + "ffn_up", p + "ffn_down")
        x = self._norm(x, "v.post_ln").reshape(rows * cols // 4, 4 * self.width)
        return self._mlp(x, "mm.0", "mm.2"), (rows // 2, cols // 2)
