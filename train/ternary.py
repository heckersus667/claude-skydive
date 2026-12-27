"""Layers whose weights are -1, 0 or +1 (times a fixed scale) and stay that way while they learn.

There is no hidden full-precision copy. Each weight has one small counter (int8). A training step adds the
gradient's vote to it. When the counter reaches a threshold, the weight moves one step (-1 to 0, 0 to +1, ...)
and the counter starts again. The scales are never touched, so the result fits the original file format exactly.

Method and parts of this code: ternary-counter by Bacem Ben Hamed (MIT, see THIRD_PARTY.md).
"""
from __future__ import annotations

from dataclasses import dataclass

import torch
import torch.nn as nn


@dataclass
class Rule:
    """The paper's settings."""
    threshold: float = 32.0
    vote: float = 0.1
    leak: float = 0.003         # old votes fade: chance per step, times the counter, to move one toward zero


def unpack(codes: torch.Tensor) -> torch.Tensor:
    """uint8 [rows, cols / 4] -> int8 [rows, cols] of -1, 0, +1."""
    shifts = torch.tensor([0, 2, 4, 6], dtype=torch.uint8, device=codes.device)
    return ((codes.unsqueeze(-1) >> shifts) & 3).reshape(codes.shape[0], -1).to(torch.int8) - 1


def pack(weights: torch.Tensor) -> torch.Tensor:
    v = (weights + 1).to(torch.uint8).reshape(weights.shape[0], -1, 4)
    return v[..., 0] | (v[..., 1] << 2) | (v[..., 2] << 4) | (v[..., 3] << 6)


def matmul(x: torch.Tensor, w: torch.Tensor) -> torch.Tensor:
    """x @ w with a float32 result. Half precision weights are multiplied in half precision, each row scaled to
    at most 1 first so nothing overflows (free GPUs of the T4 kind have no fast bfloat16)."""
    if w.dtype != torch.float16:
        return x @ w
    top = x.abs().amax(-1, keepdim=True).clamp(min=1e-30)
    return ((x / top).half() @ w).float() * top


class _Apply(torch.autograd.Function):
    @staticmethod
    def forward(ctx, x, anchor, layer):
        ctx.layer = layer
        ctx.save_for_backward(x)
        return matmul(x, layer.weight().t())

    @staticmethod
    def backward(ctx, gy):
        (x,), layer = ctx.saved_tensors, ctx.layer
        gx = matmul(gy, layer.weight())             # with the weights of the forward pass
        if layer.learning:
            g, x = gy.reshape(-1, gy.shape[-1]), x.reshape(-1, x.shape[-1])
            layer.vote(g.t() @ x)                   # this layer's gradient; it is dropped right after
        return gx, torch.zeros_like(layer.anchor), None


class TernaryLinear(nn.Module):
    def __init__(self, name: str, codes: torch.Tensor, scales: torch.Tensor, rotate=None, rule: Rule | None = None,
                 half: bool = False):
        super().__init__()
        self.dtype = torch.float16 if half else torch.float32
        self.name, self.rotate, self.rule = name, rotate, rule or Rule()
        self.rows, self.cols, self.group = codes.shape[0], codes.shape[1] * 4, codes.shape[1] * 4 // scales.shape[1]
        self.register_buffer("codes", codes)
        self.register_buffer("scales", scales)
        self.register_buffer("counter", torch.zeros(self.rows, self.cols, dtype=torch.int8, device=codes.device))
        # one dummy number that wants a gradient, so autograd visits this layer; it is never changed
        self.anchor = nn.Parameter(torch.zeros((), device=codes.device))
        self.learning = False

    def weight(self) -> torch.Tensor:
        w = unpack(self.codes).to(self.dtype).reshape(self.rows, -1, self.group)
        return (w * self.scales.to(self.dtype).unsqueeze(-1)).reshape(self.rows, self.cols)

    def forward(self, x: torch.Tensor, rotated: torch.Tensor | None = None) -> torch.Tensor:
        if rotated is not None:
            x = rotated
        elif self.rotate is not None:
            x = self.rotate(x)
        return _Apply.apply(x, self.anchor, self)

    @torch.no_grad()
    def vote(self, grad: torch.Tensor) -> None:
        r = self.rule
        size = grad.pow(2).mean().sqrt()
        if not torch.isfinite(size):
            raise FloatingPointError(f"the gradient of {self.name} is not a number")
        c = self.counter.float()
        if r.leak:
            c -= c.sign() * (torch.rand_like(c) < r.leak * c.abs()).float()
        ballot = grad * (-r.vote / size.clamp(min=1e-30))
        c = (c + torch.floor(ballot + torch.rand_like(c))).clamp(-127, 127)     # rounded by chance, right on average
        up, down = c >= r.threshold, c <= -r.threshold
        moved = up | down
        if bool(moved.any()):
            w = (unpack(self.codes) + up.to(torch.int8) - down.to(torch.int8)).clamp(-1, 1)
            self.codes.copy_(pack(w))
            c = c.masked_fill(moved, 0)
        self.counter.copy_(c.to(torch.int8))
