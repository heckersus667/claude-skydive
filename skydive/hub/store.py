"""What the hub remembers between restarts: one small JSON file that only the owner's user can read.

Tokens and session ids are kept as SHA-256 hashes. They are long random values, so a plain hash is enough.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

SECTIONS = ("settings", "sessions", "clients", "access", "refresh", "hosts", "browsers")


def hashed(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    def __init__(self, folder: Path | None):
        self._file = folder / "hub.json" if folder else None
        self.data: dict[str, dict] = {name: {} for name in SECTIONS}
        if self._file:
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            if self._file.exists():
                saved = json.loads(self._file.read_text(encoding="utf-8"))
                self.data.update({name: saved.get(name) or {} for name in SECTIONS})

    def __getitem__(self, section: str) -> dict:
        return self.data[section]

    def save(self) -> None:
        now = time.time()
        for section in ("sessions", "access", "refresh"):
            self.data[section] = {key: item for key, item in self.data[section].items() if item.get("expires", now + 1) > now}
        if not self._file:
            return
        handle, name = tempfile.mkstemp(dir=self._file.parent)  # made with mode 0600
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(self.data, out)
        os.replace(name, self._file)
