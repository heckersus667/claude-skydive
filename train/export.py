"""Write the trained weights into a copy of the base GGUF, and prove what changed.

    python -m train.export base.gguf trained.gguf        prints the proof for two existing files
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import numpy as np

from skydive.pilot.patch import sha256, write_patch
from train.gguf_file import TERNARY_TYPES, Gguf


def export(base: Path, codes: dict[str, np.ndarray], out: Path) -> None:
    """Same file, same scales; only the 2-bit codes of the trained tensors are replaced."""
    shutil.copyfile(base, out)
    tensors = Gguf(base).tensors
    whole = np.memmap(out, np.uint8, "r+")
    for name, new in codes.items():
        t = tensors[name]
        group = TERNARY_TYPES[t.type]
        rows, cols = t.shape
        blocks = whole[t.offset:t.offset + len(t.data)].reshape(rows, cols // group, 2 + group // 4)
        blocks[..., 2:] = new.reshape(rows, cols // group, group // 4)
    whole.flush()


def prove(base: Path, new: Path) -> dict:
    """Read both files from disk and compare them bit by bit. Raises if anything but ternary codes changed."""
    a, b = Gguf(base), Gguf(new)
    first = min(t.offset for t in a.tensors.values())
    with open(base, "rb") as f, open(new, "rb") as g:
        if f.read(first) != g.read(first) or base.stat().st_size != new.stat().st_size:
            raise AssertionError("the file header or size changed")
    weights = changed = tensors = 0
    counts = np.zeros(4, np.int64)
    for name, t in a.tensors.items():
        u = b.tensors[name]
        if t.type not in TERNARY_TYPES:
            if not np.array_equal(t.data, u.data):
                raise AssertionError(f"{name} is not a ternary tensor but changed")
            continue
        (scale_a, codes_a), (scale_b, codes_b) = t.ternary(), u.ternary()
        if scale_a.tobytes() != scale_b.tobytes():
            raise AssertionError(f"a scale changed in {name}")
        per_byte = np.bincount(codes_b.ravel(), minlength=256)
        for shift in (0, 2, 4, 6):                              # how often each of the four 2-bit codes occurs
            counts += np.bincount((np.arange(256) >> shift) & 3, per_byte, 4).astype(np.int64)
        diff = codes_a ^ codes_b
        diff = (diff | diff >> 1) & 0x55                        # one bit left per weight that differs
        changed += sum(int(np.count_nonzero(diff & bit)) for bit in (1, 4, 16, 64))
        weights += t.shape[0] * t.shape[1]
        tensors += 1
    if counts[3]:
        raise AssertionError(f"{counts[3]} weights are not -1, 0 or +1 times their scale")
    if counts.sum() != weights:
        raise AssertionError("some weights were not counted")
    return {"ternary_tensors": tensors, "ternary_weights": weights, "minus_one": int(counts[0]),
            "zero": int(counts[1]), "plus_one": int(counts[2]), "anything_else": int(counts[3]),
            "changed_weights": changed, "changed_percent": 100 * changed / weights, "scales_changed": 0}


def make_patch(base: Path, new: Path, out: Path, note: str = "") -> dict:
    a, b = np.memmap(base, np.uint8, "r"), np.memmap(new, np.uint8, "r")
    size = 1 << 24
    at = np.concatenate([np.flatnonzero(a[i:i + size] != b[i:i + size]) + i for i in range(0, len(a), size)])
    info = {"base_name": base.name, "base_sha256": sha256(base), "result_sha256": sha256(new),
            "changed_bytes": len(at), "note": note}
    write_patch(out, info, np.diff(at, prepend=0).astype("<u4").tobytes(), np.asarray(b)[at].tobytes())
    return info


if __name__ == "__main__":
    print(json.dumps(prove(Path(sys.argv[1]), Path(sys.argv[2])), indent=2))
