"""Write a tiny random ternary model and image encoder with the same structure as the real ones.

It knows nothing. It exists so the tests can check the training code, the export and the server without a download.
The language model layout follows make_tiny_bonsai.py from ternary-counter (MIT, see THIRD_PARTY.md).

    python -m train.make_tiny OUT_DIR
      --pq2   the 128-group packing
      --float the same ternary values stored as float32: llama-server then skips its int8 rounding of activations
      --big   the full 2B shapes, for speed tests
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from train.gguf_file import BF16, F32, PQ2_0, Q2_0, Q8_0, TERNARY_TYPES, write

TINY = dict(embd=256, layers=4, heads=2, kv=1, head_dim=128, rot=32, state=64, k_heads=2, v_heads=4, ff=512,
            block=64, sections=[6, 5, 5, 0], v_embd=64, v_layers=2, v_heads_n=4, v_ff=128, v_side=8)
# Shapes of the real 2B, for speed tests only. Text sizes are from public configs, see train/README.md.
BIG = dict(embd=2048, layers=24, heads=8, kv=2, head_dim=256, rot=64, state=128, k_heads=8, v_heads=16, ff=6144,
           block=512, sections=[11, 11, 10, 0], v_embd=1024, v_layers=24, v_heads_n=16, v_ff=4096, v_side=48)
SPECIAL = ["<|endoftext|>", "<|im_start|>", "<|im_end|>", "<|vision_start|>", "<|vision_end|>", "<|image_pad|>",
           "<think>", "</think>"]
TEMPLATE = (
    "{% for m in messages %}{{ '<|im_start|>' + m.role + '\\n' }}"
    "{% if m.content is string %}{{ m.content }}{% else %}{% for p in m.content %}"
    "{% if p.type == 'text' %}{{ p.text }}{% else %}{{ '<|vision_start|><|image_pad|><|vision_end|>' }}{% endif %}"
    "{% endfor %}{% endif %}{{ '<|im_end|>\\n' }}{% endfor %}"
    "{% if add_generation_prompt %}{{ '<|im_start|>assistant\\n<think>\\n\\n</think>\\n\\n' }}{% endif %}")


def byte_symbols() -> list[str]:
    """The 256 printable stand-ins that byte-level tokenizers use."""
    keep = [*range(33, 127), *range(161, 173), *range(174, 256)]
    table = {b: chr(b) for b in keep}
    extra = 0
    for b in range(256):
        if b not in table:
            table[b] = chr(256 + extra)
            extra += 1
    return [table[b] for b in range(256)]


def make(out: Path, *, pack: int = Q2_0, big: bool = False, as_float: bool = False, seed: int = 7) -> tuple[Path, Path]:
    s = BIG if big else TINY
    rng = np.random.default_rng(seed)
    group = TERNARY_TYPES[pack]
    E, inner = s["embd"], s["state"] * s["v_heads"]
    tensors: list[tuple[str, int, tuple[int, ...], bytes]] = []
    folded: list[str] = []

    def ternary(name: str, rows: int, cols: int, scale: float, fold: bool = True) -> None:
        # each group of weights has its own scale, and codes 0, 1, 2 for -1, 0, +1
        q = rng.choice(np.array([0, 1, 2], np.uint8), size=(rows, cols // group, group // 4, 4), p=[.3, .4, .3])
        codes = q[..., 0] | q[..., 1] << 2 | q[..., 2] << 4 | q[..., 3] << 6
        d = (scale * (0.5 + rng.random((rows, cols // group)))).astype(np.float16)
        if as_float:
            values = (q.reshape(rows, cols // group, group).astype(np.float32) - 1) * d[..., None].astype(np.float32)
            tensors.append((name, F32, (rows, cols), values.tobytes()))
        else:
            blocks = np.concatenate([d[..., None].view(np.uint8), codes], -1)
            tensors.append((name, pack, (rows, cols), blocks.tobytes()))
        if fold:
            folded.append(name)

    def dense(name: str, shape: tuple[int, ...], mean: float = 0.0, std: float = 0.1) -> None:
        tensors.append((name, F32, shape, (mean + std * rng.standard_normal(shape)).astype(np.float32).tobytes()))

    vocab = byte_symbols() + SPECIAL
    if big:
        vocab += [f"<unused{i}>" for i in range(248320 - len(vocab))]
    ternary("token_embd.weight", len(vocab), E, 0.15 if not big else 0.02, fold=False)
    dense("output_norm.weight", (E,), 1.0)
    recurrent = []
    for i in range(s["layers"]):
        p = f"blk.{i}."
        dense(p + "attn_norm.weight", (E,), 1.0)
        dense(p + "post_attention_norm.weight", (E,), 1.0)
        for name, rows, cols in (("ffn_gate", s["ff"], E), ("ffn_up", s["ff"], E), ("ffn_down", E, s["ff"])):
            ternary(f"{p}{name}.weight", rows, cols, 1.5 / np.sqrt(cols))
        recurrent.append((i + 1) % 4 != 0)
        if recurrent[-1]:
            conv = 2 * s["state"] * s["k_heads"] + inner
            ternary(p + "attn_qkv.weight", conv, E, 1.5 / np.sqrt(E))
            ternary(p + "attn_gate.weight", inner, E, 1.5 / np.sqrt(E))
            ternary(p + "ssm_out.weight", E, inner, 1.5 / np.sqrt(inner))
            dense(p + "ssm_conv1d.weight", (conv, 4), 0, 0.4)
            dense(p + "ssm_dt.bias", (s["v_heads"],), 0, 1)
            a = -np.exp(0.5 * rng.standard_normal(s["v_heads"])).astype(np.float32)
            tensors.append((p + "ssm_a", F32, (s["v_heads"],), a.tobytes()))
            dense(p + "ssm_beta.weight", (s["v_heads"], E))
            dense(p + "ssm_alpha.weight", (s["v_heads"], E))
            dense(p + "ssm_norm.weight", (s["state"],), 1.0)
        else:
            wide = s["heads"] * s["head_dim"]
            ternary(p + "attn_q.weight", 2 * wide, E, 1.5 / np.sqrt(E))
            ternary(p + "attn_k.weight", s["kv"] * s["head_dim"], E, 1.5 / np.sqrt(E))
            ternary(p + "attn_v.weight", s["kv"] * s["head_dim"], E, 1.5 / np.sqrt(E))
            ternary(p + "attn_output.weight", E, wide, 1.5 / np.sqrt(wide))
            dense(p + "attn_q_norm.weight", (s["head_dim"],), 1.0)
            dense(p + "attn_k_norm.weight", (s["head_dim"],), 1.0)

    widths = sorted({E, s["ff"], inner, s["heads"] * s["head_dim"]})
    a = "qwen35."
    meta = {
        "general.architecture": "qwen35", "general.name": "tiny-random-ternary",
        a + "context_length": 32768, a + "embedding_length": E, a + "block_count": s["layers"],
        a + "feed_forward_length": s["ff"], a + "full_attention_interval": 4,
        a + "attention.head_count": s["heads"], a + "attention.head_count_kv": s["kv"],
        a + "attention.key_length": s["head_dim"], a + "attention.value_length": s["head_dim"],
        a + "attention.layer_norm_rms_epsilon": 1e-6, a + "rope.dimension_count": s["rot"],
        a + "rope.freq_base": 10000.0, a + "rope.dimension_sections": s["sections"],
        a + "ssm.conv_kernel": 4, a + "ssm.inner_size": inner, a + "ssm.state_size": s["state"],
        a + "ssm.time_step_rank": s["v_heads"], a + "ssm.group_count": s["k_heads"],
        "tokenizer.ggml.model": "gpt2", "tokenizer.ggml.pre": "default", "tokenizer.ggml.tokens": vocab,
        "tokenizer.ggml.token_type": [1] * 256 + [3] * (len(vocab) - 256), "tokenizer.ggml.merges": ["a b"],
        "tokenizer.ggml.eos_token_id": 258, "tokenizer.ggml.bos_token_id": 256, "tokenizer.ggml.add_bos_token": False,
        "tokenizer.chat_template": TEMPLATE,
        "prism.hadamard.version": 2, "prism.hadamard.tied_output": True, "prism.hadamard.block_size": s["block"],
        "prism.hadamard.transform": "normalized-sylvester-walsh-hadamard",
        "prism.hadamard.axis": "input-last-dimension", "prism.hadamard.sign_mode": "explicit",
        "prism.hadamard.weight_names": folded, "prism.hadamard.inverse_weight_names": ["token_embd.weight"],
        "prism.hadamard.sign_widths": widths,
        "prism.hadamard.sign_values": [int(x) for w in widths for x in rng.choice([-1, 1], w)],
        "prism.hadamard.gdn_v_grouped": True,
    }
    out.mkdir(parents=True, exist_ok=True)
    model, images = out / "tiny.gguf", out / "tiny-mmproj.gguf"
    write(model, meta, tensors)

    # The image encoder is not ternary in the real model either.
    tensors = []
    V, side = s["v_embd"], s["v_side"]

    def half(name: str, shape: tuple[int, ...], mean: float = 0.0, std: float = 0.1) -> None:
        x = (mean + std * rng.standard_normal(shape)).astype(np.float32)
        if big and len(shape) == 2 and "position" not in name:      # the real small file is Q8_0
            b = x.reshape(-1, 32)
            d = np.abs(b).max(1, keepdims=True) / 127
            raw = np.concatenate([d.astype(np.float16).view(np.uint8), np.round(b / d).astype(np.int8).view(np.uint8)], 1)
            tensors.append((name, Q8_0, shape, raw.tobytes()))
        elif len(shape) == 2 and "position" not in name:
            tensors.append((name, BF16, shape, (x.view(np.uint32) >> 16).astype(np.uint16).tobytes()))
        else:
            tensors.append((name, F32, shape, x.tobytes()))

    half("v.patch_embd.weight", (V, 3, 16, 16), 0, 0.02)
    half("v.patch_embd.weight.1", (V, 3, 16, 16), 0, 0.02)
    half("v.patch_embd.bias", (V,))
    half("v.position_embd.weight", (side * side, V))
    std = 1 / np.sqrt(V)
    for i in range(s["v_layers"]):
        p = f"v.blk.{i}."
        for ln in ("ln1", "ln2"):
            half(f"{p}{ln}.weight", (V,), 1.0)
            half(f"{p}{ln}.bias", (V,))
        for name, rows, cols in (("attn_qkv", 3 * V, V), ("attn_out", V, V), ("ffn_up", s["v_ff"], V),
                                 ("ffn_down", V, s["v_ff"])):
            half(f"{p}{name}.weight", (rows, cols), 0, std)
            half(f"{p}{name}.bias", (rows,))
    half("v.post_ln.weight", (V,), 1.0)
    half("v.post_ln.bias", (V,))
    half("mm.0.weight", (4 * V, 4 * V), 0, std / 2)
    half("mm.0.bias", (4 * V,))
    half("mm.2.weight", (E, 4 * V), 0, std / 2)
    half("mm.2.bias", (E,))
    c = "clip.vision."
    write(images, {
        "general.architecture": "clip", "clip.has_vision_encoder": True, "clip.projector_type": "qwen3vl_merger",
        "clip.use_gelu": True, c + "image_size": side * 16, c + "patch_size": 16, c + "embedding_length": V,
        c + "feed_forward_length": s["v_ff"], c + "projection_dim": E, c + "block_count": s["v_layers"],
        c + "attention.head_count": s["v_heads_n"], c + "attention.layer_norm_epsilon": 1e-6,
        c + "image_mean": [0.5, 0.5, 0.5], c + "image_std": [0.5, 0.5, 0.5], c + "spatial_merge_size": 2,
    }, tensors)
    return model, images


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    ap.add_argument("--pq2", action="store_true")
    ap.add_argument("--float", action="store_true", dest="as_float")
    ap.add_argument("--big", action="store_true")
    args = ap.parse_args()
    for p in make(args.out, pack=PQ2_0 if args.pq2 else Q2_0, big=args.big, as_float=args.as_float):
        print(p, p.stat().st_size)
