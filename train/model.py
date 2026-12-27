"""The language model of Ternary Bonsai 2 (a Qwen3.5 hybrid) in PyTorch, read straight from its 2-bit GGUF.

Follows src/models/qwen35.cpp of PrismML's llama.cpp fork (MIT) and the text-only port in ternary-counter (MIT),
see THIRD_PARTY.md. New here: image input with 2D positions, both 2-bit packings, a chunked linear-attention kernel
without extra packages. train/check.py compares it with the real server before any GPU time is spent.
"""
from __future__ import annotations

import math
from pathlib import Path

import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.checkpoint import checkpoint

from train.gguf_file import TERNARY_TYPES, Gguf, GgufError, Tensor, unpack_np
from train.ternary import Rule, TernaryLinear, matmul


def need(ok: bool, text: str) -> None:
    if not ok:
        raise GgufError(f"This model file is not what the training code expects: {text}")


class Rotation:
    """The fixed Hadamard rotation in front of a ternary weight: signs, then a normalized transform per block."""

    def __init__(self, h: torch.Tensor, signs: torch.Tensor | None, regroup: tuple[int, int, int] | None = None):
        self.h, self.signs, self.regroup = h, signs, regroup

    def __call__(self, x: torch.Tensor) -> torch.Tensor:
        shape = x.shape
        if self.regroup:                    # value heads stored next to their key head
            size, k_heads, rep = self.regroup
            x = x.reshape(*shape[:-1], rep, k_heads, size).transpose(-3, -2).reshape(shape)
        if self.signs is not None:
            x = x * self.signs
        return (x.reshape(*shape[:-1], -1, self.h.shape[0]) @ self.h).reshape(shape)

    def back(self, x: torch.Tensor) -> torch.Tensor:
        """For embedding rows, which are stored rotated."""
        x = (x.reshape(*x.shape[:-1], -1, self.h.shape[0]) @ self.h).reshape(x.shape)
        return x * self.signs if self.signs is not None else x


def hadamard(n: int, device: torch.device) -> torch.Tensor:
    h = torch.ones(1, 1, device=device)
    while h.shape[0] < n:
        h = torch.cat([torch.cat([h, h], 1), torch.cat([h, -h], 1)], 0)
    return h / math.sqrt(n)


class Dense(nn.Module):
    def __init__(self, w: torch.Tensor, rotate: Rotation | None):
        super().__init__()
        self.register_buffer("w", w)
        self.rotate = rotate

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return (self.rotate(x) if self.rotate else x) @ self.w.t()


def rms(x: torch.Tensor, w: torch.Tensor, eps: float) -> torch.Tensor:
    return x * torch.rsqrt(x.pow(2).mean(-1, keepdim=True) + eps) * w


def delta_rule(q, k, v, decay, beta, chunk: int = 64):
    """Gated delta rule for q, k, v [T, H, D] and decay (log), beta [T, H]:
        S = S * exp(decay);  S = S + beta * (v - S k) k^T;  out = S q
    Solved chunk by chunk as a small triangular system instead of token by token."""
    T, H, D = q.shape
    q, k, v = (z.transpose(0, 1) for z in (q, k, v))                        # [H, T, D]
    decay, beta = decay.t(), beta.t()                                       # [H, T]
    state = q.new_zeros(H, D, D)
    out = []
    for a in range(0, T, chunk):
        qc, kc, vc, b = q[:, a:a + chunk], k[:, a:a + chunk], v[:, a:a + chunk], beta[:, a:a + chunk, None]
        total = decay[:, a:a + chunk].cumsum(-1)
        fade = (total[:, :, None] - total[:, None, :]).clamp(max=0).exp()   # decay from token i to token t
        since = total[:, :, None].exp()                                     # decay from the chunk start to token t
        mix = (b * fade * (kc @ kc.transpose(1, 2))).tril(-1)
        eye = torch.eye(mix.shape[-1], device=q.device, dtype=q.dtype)
        fix = torch.linalg.solve_triangular(eye + mix, b * (vc - since * (kc @ state.transpose(1, 2))), upper=False,
                                            unitriangular=True)
        out.append(since * (qc @ state.transpose(1, 2)) + (fade * (qc @ kc.transpose(1, 2))).tril() @ fix)
        state = since[:, -1:] * state + (fade[:, -1, :, None] * fix).transpose(1, 2) @ kc
    return torch.cat(out, 1).transpose(0, 1)


def positions(before: int, grid: tuple[int, int] | None, after: int, device) -> torch.Tensor:
    """[T, 4] time, row, column, 0. Text counts up; an image sits at one time step and uses rows and columns."""
    def text(start: int, n: int) -> torch.Tensor:
        p = torch.arange(start, start + n, device=device)
        return torch.stack([p, p, p, torch.zeros_like(p)], 1)
    parts = [text(0, before)]
    at = before
    if grid:
        rows, cols = grid
        y, x = torch.meshgrid(torch.arange(rows, device=device), torch.arange(cols, device=device), indexing="ij")
        y, x = y.flatten() + at, x.flatten() + at
        parts.append(torch.stack([torch.full_like(y, at), y, x, torch.zeros_like(y)], 1))
        at += max(rows, cols)
    parts.append(text(at, after))
    return torch.cat(parts).float()


class Bonsai(nn.Module):
    def __init__(self, path: str | Path, device: str = "cpu", rule: Rule | None = None, half: bool | None = None):
        """half: multiply in half precision. The default is yes on a GPU, no on a processor."""
        super().__init__()
        g = Gguf(path)
        half = torch.device(device).type == "cuda" if half is None else half
        self.path, self.device, self.rule = Path(path), torch.device(device), rule or Rule()
        need(g.meta.get("general.architecture") == "qwen35", f"architecture {g.meta.get('general.architecture')!r}")

        def m(key: str):
            need(f"qwen35.{key}" in g.meta, f"the setting {key} is missing")
            return g.meta[f"qwen35.{key}"]
        self.width, self.depth = int(m("embedding_length")), int(m("block_count"))
        self.heads, self.kv = int(m("attention.head_count")), int(m("attention.head_count_kv"))
        self.head_dim, self.eps = int(m("attention.key_length")), float(m("attention.layer_norm_rms_epsilon"))
        self.rot_dims, self.rope_base = int(m("rope.dimension_count")), float(m("rope.freq_base"))
        self.sections = [int(s) for s in m("rope.dimension_sections")]
        self.conv_len, inner = int(m("ssm.conv_kernel")), int(m("ssm.inner_size"))
        self.key_size, self.v_heads, self.k_heads = (int(m(f"ssm.{k}")) for k in
                                                     ("state_size", "time_step_rank", "group_count"))
        self.val_size = inner // self.v_heads
        need(self.key_size == self.val_size, "key and value heads differ in size")

        # the rotation contract of Bonsai 2
        p = "prism.hadamard."
        need(g.meta.get(p + "version") in (1, 2), "no known Hadamard rotation (is this a Bonsai 2 file?)")
        need(g.meta.get(p + "transform") == "normalized-sylvester-walsh-hadamard", "unknown rotation")
        need(g.meta.get(p + "axis") == "input-last-dimension", "unknown rotation axis")
        need(g.meta.get(p + "sign_mode") in ("explicit", "none", None), "unknown sign mode")
        h = hadamard(int(g.meta[p + "block_size"]), self.device)
        need(h.shape[0] == g.meta[p + "block_size"], "rotation size is not a power of two")
        signs, at = {}, 0
        for w in g.meta.get(p + "sign_widths", []) if g.meta.get(p + "sign_mode") == "explicit" else []:
            signs[w] = torch.tensor(g.meta[p + "sign_values"][at:at + w], dtype=torch.float32, device=self.device)
            at += w
        rotated, inverse = set(g.meta[p + "weight_names"]), set(g.meta.get(p + "inverse_weight_names", []))
        grouped = bool(g.meta.get(p + "gdn_v_grouped", False))
        shared: dict[tuple, Rotation] = {}

        def rotation(width: int, regroup=None) -> Rotation:
            need(not signs or width in signs, f"no signs for width {width}")
            need(width % h.shape[0] == 0, f"width {width} does not fit rotation blocks of {h.shape[0]}")
            return shared.setdefault((width, regroup), Rotation(h, signs.get(width), regroup))

        def get(name: str) -> Tensor:
            need(name in g.tensors, f"the tensor {name} is missing")
            return g.tensors[name]

        def vec(name: str) -> torch.Tensor:
            return torch.from_numpy(get(name).numpy()).to(self.device)

        def linear(name: str, regroup=None) -> nn.Module:
            t = get(name)
            rotate = rotation(t.shape[1], regroup) if name in rotated else None
            if t.type not in TERNARY_TYPES:
                return Dense(vec(name), rotate)
            scales, codes = t.ternary()
            need(not (codes & (codes >> 1) & 0x55).any(), f"{name} holds a value other than -1, 0, +1")
            return TernaryLinear(name, torch.from_numpy(codes).to(self.device),
                                 torch.from_numpy(scales).to(self.device), rotate, self.rule, half)

        e = get("token_embd.weight")
        need("output.weight" not in g.tensors, "a separate output head")
        self.vocab = e.shape[0]
        table = torch.from_numpy(e.numpy())
        self.table = (table.half() if half else table).to(self.device)     # frozen
        self.table_rot = rotation(self.width) if "token_embd.weight" in inverse else None
        self.head_rot = rotation(self.width) if g.meta.get(p + "tied_output") else None
        self.out_norm = vec("output_norm.weight")
        self.blocks: list[dict] = []
        for i in range(self.depth):
            b = f"blk.{i}."
            block = {"norm1": vec(b + "attn_norm.weight"), "norm2": vec(b + "post_attention_norm.weight"),
                     "gate": linear(b + "ffn_gate.weight"), "up": linear(b + "ffn_up.weight"),
                     "down": linear(b + "ffn_down.weight")}
            if b + "ssm_a" in g.tensors:
                regroup = (self.val_size, self.k_heads, self.v_heads // self.k_heads) if grouped else None
                block |= {"qkv": linear(b + "attn_qkv.weight"), "z": linear(b + "attn_gate.weight"),
                          "beta": linear(b + "ssm_beta.weight"), "alpha": linear(b + "ssm_alpha.weight"),
                          "conv": vec(b + "ssm_conv1d.weight"), "dt": vec(b + "ssm_dt.bias"), "a": vec(b + "ssm_a"),
                          "norm3": vec(b + "ssm_norm.weight"), "out": linear(b + "ssm_out.weight", regroup)}
            else:
                block |= {"q": linear(b + "attn_q.weight"), "k": linear(b + "attn_k.weight"),
                          "v": linear(b + "attn_v.weight"), "o": linear(b + "attn_output.weight"),
                          "q_norm": vec(b + "attn_q_norm.weight"), "k_norm": vec(b + "attn_k_norm.weight")}
            self.blocks.append(block)
            for name, part in block.items():
                if isinstance(part, nn.Module):
                    self.add_module(f"b{i}_{name}", part)
        self.ternary = [x for x in self.modules() if isinstance(x, TernaryLinear)]
        need(bool(self.ternary), "no ternary weights found")
        # which of time, row, column turns each pair of the rotary embedding (interleaved, as in ggml)
        s, n = self.sections, sum(self.sections)
        need(n > 0, "no 2D position sections")
        self.turn_by = [next((axis for axis in (0, 1, 2) if i % n % 3 == axis and i % n < 3 * s[axis]), 3)
                        for i in range(self.rot_dims // 2)]

    # ---- forward
    def _rope(self, pos: torch.Tensor):
        n = self.rot_dims // 2
        speed = self.rope_base ** (-torch.arange(n, device=self.device, dtype=torch.float32) * 2 / self.rot_dims)
        angle = pos[:, self.turn_by] * speed
        return angle.cos()[:, None], angle.sin()[:, None]

    def _turn(self, x: torch.Tensor, rope) -> torch.Tensor:
        n, (cos, sin) = self.rot_dims // 2, rope
        a, b = x[..., :n], x[..., n:2 * n]
        return torch.cat([a * cos - b * sin, b * cos + a * sin, x[..., 2 * n:]], -1)

    @staticmethod
    def _together(x: torch.Tensor, *layers: nn.Module) -> list[torch.Tensor]:
        """Run layers that share one rotation on the same input, rotating only once."""
        first = layers[0].rotate
        if first and all(isinstance(y, TernaryLinear) and y.rotate is first for y in layers):
            turned = first(x)
            return [y(x, turned) for y in layers]
        return [y(x) for y in layers]

    def _attention(self, b: dict, x: torch.Tensor, rope) -> torch.Tensor:
        T, H, D = len(x), self.heads, self.head_dim
        q, k, v = self._together(x, b["q"], b["k"], b["v"])
        q = q.view(T, H, 2 * D)
        q, gate = q[..., :D], q[..., D:].reshape(T, H * D)
        q = self._turn(rms(q, b["q_norm"], self.eps), rope)
        k = self._turn(rms(k.view(T, self.kv, D), b["k_norm"], self.eps), rope)
        k, v = (z.repeat_interleave(H // self.kv, 1) for z in (k, v.view(T, self.kv, D)))
        out = F.scaled_dot_product_attention(*(z.transpose(0, 1)[None] for z in (q, k, v)), is_causal=True)
        return b["o"](out[0].transpose(0, 1).reshape(T, H * D) * torch.sigmoid(gate))

    def _linear_attention(self, b: dict, x: torch.Tensor) -> torch.Tensor:
        T, D = len(x), self.key_size
        qkv, z = self._together(x, b["qkv"], b["z"])
        beta = torch.sigmoid(b["beta"](x))
        decay = F.softplus(b["alpha"](x) + b["dt"]) * b["a"]
        wide = qkv.shape[-1]
        qkv = F.conv1d(F.pad(qkv.t()[None], (self.conv_len - 1, 0)), b["conv"].reshape(wide, 1, -1), groups=wide)
        q, k, v = F.silu(qkv[0].t()).split([D * self.k_heads, D * self.k_heads, D * self.v_heads], -1)
        rep = self.v_heads // self.k_heads
        q, k = (w.reshape(T, self.k_heads, D) for w in (q, k))
        q, k = ((w / w.norm(dim=-1, keepdim=True).clamp(min=self.eps)).repeat(1, rep, 1) for w in (q, k))
        out = delta_rule(q / math.sqrt(D), k, v.reshape(T, self.v_heads, D), decay, beta)
        out = rms(out, b["norm3"], self.eps) * F.silu(z.view(T, self.v_heads, D))
        return b["out"](out.reshape(T, self.v_heads * D))

    def _block(self, i: int, h: torch.Tensor, rope) -> torch.Tensor:
        b = self.blocks[i]
        x = rms(h, b["norm1"], self.eps)
        h = h + (self._linear_attention(b, x) if "qkv" in b else self._attention(b, x, rope))
        x = rms(h, b["norm2"], self.eps)
        gate, up = self._together(x, b["gate"], b["up"])
        return h + b["down"](F.silu(gate) * up)

    def embed(self, ids: torch.Tensor) -> torch.Tensor:
        x = self.table[ids].float()
        return self.table_rot.back(x) if self.table_rot else x

    def forward(self, before: torch.Tensor, image: torch.Tensor | None, grid: tuple[int, int] | None,
                after: torch.Tensor) -> torch.Tensor:
        """Hidden states for: tokens, one image (already encoded), tokens."""
        parts = [self.embed(before)] + ([image.float()] if image is not None else []) + [self.embed(after)]
        h = torch.cat(parts)
        rope = self._rope(positions(len(before), grid if image is not None else None, len(after), self.device))
        for i in range(self.depth):
            if torch.is_grad_enabled():
                h = checkpoint(self._block, i, h, rope, use_reentrant=False)    # recompute instead of store
            else:
                h = self._block(i, h, rope)
        return rms(h, self.out_norm, self.eps)

    def logits(self, h: torch.Tensor) -> torch.Tensor:
        return matmul(self.head_rot(h) if self.head_rot else h, self.table.t())

    def loss(self, before, image, grid, after, n_answer: int) -> torch.Tensor:
        """Mean loss over the last n_answer tokens of `after`: the answer the pilot has to write."""
        h = self(before, image, grid, after)
        return F.cross_entropy(self.logits(h[-n_answer - 1:-1]), after[-n_answer:])

    # ---- training state
    def learn(self, on: bool) -> None:
        for layer in self.ternary:
            layer.learning = on

    def codes(self) -> dict[str, torch.Tensor]:
        return {x.name: x.codes.cpu().clone() for x in self.ternary}

    def counters(self) -> dict[str, torch.Tensor]:
        return {x.name: x.counter.cpu().clone() for x in self.ternary}

    def load(self, codes: dict[str, torch.Tensor], counters: dict[str, torch.Tensor] | None = None) -> None:
        need(set(codes) == {x.name for x in self.ternary}, "the saved training state belongs to another model")
        for x in self.ternary:
            x.codes.copy_(codes[x.name])
            if counters is not None:
                x.counter.copy_(counters[x.name])
