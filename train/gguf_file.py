"""A small reader and writer for GGUF files (version 3, little endian).

The gguf package on PyPI does not know the 2-bit type of the Bonsai 2 files yet, so this reads them directly.
Tensors are returned as memory maps: nothing is loaded until it is used.
"""
from __future__ import annotations

import mmap
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

F32, F16, Q8_0, BF16, Q2_0, PQ2_0 = 0, 1, 8, 30, 42, 142
# type -> (weights per block, bytes per block)
BLOCKS = {F32: (1, 4), F16: (1, 2), Q8_0: (32, 34), BF16: (1, 2), Q2_0: (64, 18), PQ2_0: (128, 34)}
TERNARY_TYPES = {Q2_0: 64, PQ2_0: 128}          # type -> weights that share one scale

_SCALARS = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}
_STRING, _ARRAY = 8, 9


class GgufError(ValueError):
    pass


@dataclass(frozen=True)
class Tensor:
    name: str
    type: int
    shape: tuple[int, ...]      # rows first (the reverse of the order in the file)
    offset: int                 # position in the file
    data: np.ndarray            # raw bytes

    def numpy(self) -> np.ndarray:
        """The values as float32."""
        if self.type == F32:
            a = self.data.view(np.float32)
        elif self.type == F16:
            a = self.data.view(np.float16).astype(np.float32)
        elif self.type == BF16:
            a = (self.data.view(np.uint16).astype(np.uint32) << 16).view(np.float32)
        elif self.type == Q8_0:
            b = self.data.reshape(-1, 34)
            a = b[:, 2:].view(np.int8).astype(np.float32) * np.ascontiguousarray(b[:, :2]).view(np.float16).astype(np.float32)
        elif self.type in TERNARY_TYPES:
            scale, codes = self.ternary()
            a = (unpack_np(codes).reshape(*scale.shape, -1) - 1).astype(np.float32) * scale[..., None].astype(np.float32)
        else:
            raise GgufError(f"{self.name}: tensor type {self.type} is not supported")
        return np.array(a, dtype=np.float32).reshape(self.shape)

    def ternary(self) -> tuple[np.ndarray, np.ndarray]:
        """(scales [rows, groups] as float16, 2-bit codes [rows, cols / 4] as bytes)."""
        group = TERNARY_TYPES[self.type]
        rows, cols = self.shape
        blocks = self.data.reshape(rows, cols // group, 2 + group // 4)
        scale = np.ascontiguousarray(blocks[..., :2]).view(np.float16).reshape(rows, cols // group)
        return scale, np.ascontiguousarray(blocks[..., 2:]).reshape(rows, cols // 4)


def unpack_np(codes: np.ndarray) -> np.ndarray:
    """Bytes -> four 2-bit codes each: 0, 1, 2 mean -1, 0, +1. 3 is not used by a ternary file."""
    return ((codes[..., None] >> np.array([0, 2, 4, 6], np.uint8)) & 3).reshape(*codes.shape[:-1], -1).astype(np.int8)


class Gguf:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        with open(self.path, "rb") as f:
            self._map = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        self._pos = 0
        if self._map[:4] != b"GGUF":
            raise GgufError(f"{self.path.name} is not a GGUF file")
        self._pos = 4
        version, n_tensors, n_meta = self._take("I"), self._take("Q"), self._take("Q")
        if version != 3:
            raise GgufError(f"{self.path.name}: GGUF version {version} is not supported")
        self.meta: dict[str, Any] = {}
        for _ in range(n_meta):
            key = self._string()
            self.meta[key] = self._value(self._take("I"))
        infos = []
        for _ in range(n_tensors):
            name = self._string()
            dims = [self._take("Q") for _ in range(self._take("I"))]
            infos.append((name, tuple(reversed(dims)), self._take("I"), self._take("Q")))
        align = int(self.meta.get("general.alignment", 32))
        start = -(-self._pos // align) * align
        whole = np.frombuffer(self._map, np.uint8)
        self.tensors: dict[str, Tensor] = {}
        for name, shape, kind, offset in infos:
            if kind not in BLOCKS:
                raise GgufError(f"{name}: tensor type {kind} is not supported")
            per, size = BLOCKS[kind]
            count = int(np.prod(shape, dtype=np.int64))
            if shape[-1] % per:
                raise GgufError(f"{name}: {shape[-1]} columns do not fit blocks of {per}")
            nbytes = count // per * size
            if start + offset + nbytes > len(whole):
                raise GgufError(f"{self.path.name} is cut short: {name} runs past the end of the file")
            self.tensors[name] = Tensor(name, kind, shape, start + offset, whole[start + offset:start + offset + nbytes])

    def _take(self, code: str) -> Any:
        size = struct.calcsize("<" + code)
        value, = struct.unpack_from("<" + code, self._map, self._pos)
        self._pos += size
        return value

    def _string(self) -> str:
        n = self._take("Q")
        raw = self._map[self._pos:self._pos + n]
        self._pos += n
        return raw.decode("utf-8", "replace")

    def _value(self, kind: int) -> Any:
        if kind == _STRING:
            return self._string()
        if kind == _ARRAY:
            inner, n = self._take("I"), self._take("Q")
            if inner in _SCALARS:
                code = _SCALARS[inner]
                values = struct.unpack_from(f"<{n}{code}", self._map, self._pos)
                self._pos += n * struct.calcsize("<" + code)
                return list(values)
            return [self._value(inner) for _ in range(n)]
        if kind not in _SCALARS:
            raise GgufError(f"metadata type {kind} is not supported")
        return self._take(_SCALARS[kind])


def _meta_bytes(value: Any) -> bytes:
    def text(s: str) -> bytes:
        raw = s.encode()
        return struct.pack("<Q", len(raw)) + raw
    if isinstance(value, bool):
        return struct.pack("<I?", 7, value)
    if isinstance(value, int):
        return struct.pack("<II", 4, value)
    if isinstance(value, float):
        return struct.pack("<If", 6, value)
    if isinstance(value, str):
        return struct.pack("<I", _STRING) + text(value)
    if isinstance(value, list):
        if isinstance(value[0], str):
            return struct.pack("<IIQ", _ARRAY, _STRING, len(value)) + b"".join(map(text, value))
        kind, code = (6, "f") if isinstance(value[0], float) else (5, "i")
        return struct.pack("<IIQ", _ARRAY, kind, len(value)) + struct.pack(f"<{len(value)}{code}", *value)
    raise GgufError(f"cannot write {type(value).__name__} metadata")


def write(path: str | Path, meta: dict[str, Any], tensors: list[tuple[str, int, tuple[int, ...], bytes]]) -> None:
    """tensors: (name, type, shape with rows first, raw bytes)."""
    head = [b"GGUF", struct.pack("<IQQ", 3, len(tensors), len(meta))]
    for key, value in meta.items():
        raw = key.encode()
        head += [struct.pack("<Q", len(raw)), raw, _meta_bytes(value)]
    offset = 0
    for name, kind, shape, data in tensors:
        raw = name.encode()
        head += [struct.pack("<Q", len(raw)), raw, struct.pack("<I", len(shape)),
                 struct.pack(f"<{len(shape)}Q", *reversed(shape)), struct.pack("<IQ", kind, offset)]
        offset += -(-len(data) // 32) * 32
    front = b"".join(head)
    with open(path, "wb") as f:
        f.write(front + bytes(-len(front) % 32))
        for *_, data in tensors:
            f.write(data + bytes(-len(data) % 32))
