#!/usr/bin/env python3
"""Puts Claude Skydive on an iPhone, inside the a-Shell mini app. Standard library only.

It downloads the project from GitHub, keeps only the page and the launcher, and adds the command
`skydive`. Nothing else on the phone is touched. Run it again to update.

In a-Shell it opens a page where you tap Install. With --text everything happens in the terminal.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import sys
import time
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

REPO = "heckersus667/claude-skydive"
BRANCH = "main"
URL = f"https://codeload.github.com/{REPO}/zip/refs/heads/{BRANCH}"
KEEP = {"phone": "phone", "skydive/gui": "gui"}   # folder in the project -> folder on the phone
NEEDED = ("phone/launcher.py", "phone/demo/hub.py", "phone/setup_server.py", "phone/setup/index.html", "gui/index.html")
MAX_BYTES = 30_000_000

# ~ is looked up at every start: iOS changes the full path when a-Shell is updated.
COMMAND = """#!/usr/bin/env python3
import os, runpy, sys
home = os.environ.get("SKYDIVE_DOCUMENTS") or os.path.expanduser("~/Documents")
sys.path.insert(0, os.path.join(home, "claude-skydive", "phone"))
runpy.run_path(os.path.join(home, "claude-skydive", "phone", "launcher.py"), run_name="__main__")
"""


def documents() -> Path:
    return Path(os.environ.get("SKYDIVE_DOCUMENTS") or Path.home() / "Documents")


def download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as answer:
        data = answer.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("The download is too big.")
    return data


def wanted(name: str) -> PurePosixPath | None:
    """Where a file of the archive goes, or None. The first part of the name is GitHub's folder."""
    parts = PurePosixPath(name).parts[1:]
    if not parts or ".." in parts or "\\" in name:
        return None
    path = PurePosixPath(*parts)
    for source, target in KEEP.items():
        if path.is_relative_to(source):
            return PurePosixPath(target) / path.relative_to(source)
    return None


def unpack(archive: bytes, folder: Path) -> int:
    count = size = 0
    with zipfile.ZipFile(io.BytesIO(archive)) as box:
        for item in box.infolist():
            target = wanted(item.filename)
            if item.is_dir() or target is None:
                continue
            size += item.file_size
            if size > MAX_BYTES:
                raise ValueError("The files are too big.")
            file = folder / target
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(box.read(item))
            count += 1
    return count


def about(archive: bytes) -> dict:
    """What GitHub writes into the archive: the exact version and its day."""
    with zipfile.ZipFile(io.BytesIO(archive)) as box:
        commit = box.comment.decode("ascii", "replace")
        days = [item.date_time[:3] for item in box.infolist()]
    return {"commit": commit if re.fullmatch(r"[0-9a-f]{40}", commit) else "", "day": "%04d-%02d-%02d" % max(days) if days else ""}


def stage(archive: bytes) -> dict:
    """Unpacks into a folder of its own and checks it. The installed version is not touched."""
    fresh = documents() / "claude-skydive" / "new"
    shutil.rmtree(fresh, ignore_errors=True)
    try:
        count = unpack(archive, fresh)
        missing = [name for name in NEEDED if not (fresh / name).is_file()]
        if missing:
            raise ValueError("These files are missing in the download: " + ", ".join(missing))
        size = sum(file.stat().st_size for file in fresh.rglob("*") if file.is_file())
        return {**about(archive), "files": count, "bytes": size}
    except BaseException:
        shutil.rmtree(fresh, ignore_errors=True)
        raise


def finish(version: dict) -> None:
    """Only now the old version goes away. The saved hub address stays."""
    home = documents() / "claude-skydive"
    fresh = home / "new"
    for folder in KEEP.values():
        shutil.rmtree(home / folder, ignore_errors=True)
        (fresh / folder).rename(home / folder)
    shutil.rmtree(fresh, ignore_errors=True)
    command = documents() / "bin" / "skydive"
    command.parent.mkdir(parents=True, exist_ok=True)
    command.write_text(COMMAND, "utf-8")
    command.chmod(0o755)
    (home / "version.json").write_text(json.dumps({**version, "installed": int(time.time())}), "utf-8")


def show_page(version: dict) -> int:
    """The page of the version that was just downloaded. It puts the files in place when Install is tapped."""
    sys.path.insert(0, str(documents() / "claude-skydive" / "new" / "phone"))
    import setup_server
    return setup_server.main(version)


def in_ashell() -> bool:
    return os.environ.get("TERM_PROGRAM") == "a-Shell" or "/Containers/Data/Application/" in os.environ.get("HOME", "")


def main(argv: list[str]) -> int:
    if sys.version_info < (3, 10):
        print("This needs Python 3.10 or newer. Please update a-Shell mini in the App Store.")
        return 1
    flags, names = {a for a in argv if a.startswith("--")}, [a for a in argv if not a.startswith("--")]
    source = names[0] if names else URL
    print("Getting Claude Skydive ...")
    try:
        version = stage(Path(source).read_bytes() if names and "://" not in source else download(source))
        if "--page" in flags or (in_ashell() and "--text" not in flags):
            return show_page(version)
        finish(version)
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        print(f"That did not work: {error}")
        print("Nothing was changed.")
        return 1
    print(f"Done, {version['files']} files.")
    print()
    print("  skydive demo     try the page now, no hub needed")
    print("  skydive          open your hub")
    print("  skydive help     everything else")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
