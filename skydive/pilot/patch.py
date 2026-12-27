"""Our training as a small patch on top of the public base model.

The patch holds only the bytes that changed, so it stays small enough to keep in the repo or send from a phone.
Base and result are checked by hash: a wrong or damaged file is refused. Standard library only.

    python -m skydive.pilot.patch base.gguf pilot.skypatch pilot.gguf
"""
from __future__ import annotations

import array
import hashlib
import json
import mmap
import os
import shutil
import sys
import zlib
from pathlib import Path

MAGIC = b"SKYDIVE-PATCH-1\n"


def sha256(path: str | Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_patch(out: str | Path, info: dict, steps: bytes, values: bytes) -> None:
    """steps: distance from one changed byte to the next as little-endian uint32. values: the new bytes."""
    head = json.dumps(info).encode()
    with open(out, "wb") as f:
        f.write(MAGIC + len(head).to_bytes(4, "little") + head)
        for part in (steps, values):
            packed = zlib.compress(part, 9)
            f.write(len(packed).to_bytes(8, "little") + packed)


def read_patch(path: str | Path) -> tuple[dict, array.array, bytes]:
    data = Path(path).read_bytes()
    if not data.startswith(MAGIC):
        raise ValueError("this is not a Skydive patch")
    at = len(MAGIC)
    size = int.from_bytes(data[at:at + 4], "little")
    info = json.loads(data[at + 4:at + 4 + size])
    at += 4 + size
    parts = []
    for limit in (4 * info["changed_bytes"], info["changed_bytes"]):
        size = int.from_bytes(data[at:at + 8], "little")
        unpack = zlib.decompressobj()
        parts.append(unpack.decompress(data[at + 8:at + 8 + size], limit + 1))
        if len(parts[-1]) != limit:
            raise ValueError("the patch is damaged")
        at += 8 + size
    steps = array.array("I", parts[0])
    if steps.itemsize != 4 or sys.byteorder != "little":
        raise ValueError("this computer stores numbers in another way; apply the patch elsewhere")
    return info, steps, parts[1]


def apply_patch(base: str | Path, patch: str | Path, out: str | Path) -> dict:
    info, steps, values = read_patch(patch)
    if sha256(base) != info["base_sha256"]:
        raise ValueError(f"this patch belongs to another base file ({info.get('base_name', 'unknown')})")
    part = Path(f"{out}.part")
    shutil.copyfile(base, part)
    try:
        with open(part, "r+b") as f, mmap.mmap(f.fileno(), 0) as m:
            at = 0
            for step, value in zip(steps, values):
                at += step
                m[at] = value
        if sha256(part) != info["result_sha256"]:
            raise ValueError("the patched file is not the expected one")
        os.replace(part, out)
    finally:
        part.unlink(missing_ok=True)
    return info


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("usage: python -m skydive.pilot.patch base.gguf pilot.skypatch pilot.gguf")
    done = apply_patch(*sys.argv[1:])
    print(f"wrote {sys.argv[3]}: {done['changed_bytes']} bytes differ from the base model")
