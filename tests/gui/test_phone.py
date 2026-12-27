"""The installer and the skydive command, in a folder that stands in for the iPhone's Documents folder."""
from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(f"phone_{name}", ROOT / "phone" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


installer, launcher = load("install"), load("launcher")


def project_zip(extra: dict[str, str] | None = None, leave_out: str = "") -> bytes:
    """What GitHub sends: every file below one folder named after the project and the branch."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as box:
        for folder in ("phone", "skydive/gui"):
            for file in sorted((ROOT / folder).rglob("*")):
                name = file.relative_to(ROOT).as_posix()
                if file.is_file() and "__pycache__" not in name and name != leave_out:
                    box.write(file, f"claude-skydive-main/{name}")
        for name, text in {"claude-skydive-main/README.md": "x", "claude-skydive-main/skydive/hub/core.py": "x", **(extra or {})}.items():
            box.writestr(name, text)
    return out.getvalue()


@pytest.fixture
def docs(tmp_path, monkeypatch):
    folder = tmp_path / "Documents"
    folder.mkdir()
    monkeypatch.setenv("SKYDIVE_DOCUMENTS", str(folder))
    monkeypatch.setenv("SKYDIVE_LANG", "en")
    return folder


@pytest.fixture
def archive(tmp_path):
    file = tmp_path / "project.zip"
    file.write_bytes(project_zip())
    return file


def skydive(docs, *args, typed="", **more):
    """Runs the installed command the way a shell does. PATH is empty, so no browser can open."""
    env = {"SKYDIVE_DOCUMENTS": str(docs), "SKYDIVE_LANG": "en", "PATH": "", "HOME": str(docs.parent), "PYTHONDONTWRITEBYTECODE": "1", **more}
    return subprocess.run([sys.executable, "-S", str(docs / "bin" / "skydive"), *args], input=typed, env=env, capture_output=True, text=True, timeout=30)


# ---- installing ----
def test_install_puts_only_the_page_and_the_launcher_on_the_phone(docs, archive, capsys):
    assert installer.main([str(archive)]) == 0
    home = docs / "claude-skydive"
    assert sorted(p.name for p in home.iterdir()) == ["gui", "phone", "version.json"]
    assert (home / "gui" / "index.html").read_bytes() == (ROOT / "skydive/gui/index.html").read_bytes()
    assert not list(home.rglob("core.py"))
    assert os.access(docs / "bin" / "skydive", os.X_OK)
    assert "skydive demo" in capsys.readouterr().out
    assert "skydive check" in skydive(docs, "help").stdout


def test_update_keeps_the_address_and_removes_old_files(docs, archive):
    installer.main([str(archive)])
    home = docs / "claude-skydive"
    (home / "hub.json").write_text('{"hub": "https://my-hub.example"}')
    (home / "gui" / "old.js").write_text("old")
    assert installer.main([str(archive)]) == 0
    assert json.loads((home / "hub.json").read_text())["hub"] == "https://my-hub.example"
    assert not (home / "gui" / "old.js").exists()


@pytest.mark.parametrize("data", [b"not a zip", project_zip(leave_out="phone/launcher.py")])
def test_a_bad_download_leaves_the_old_version_alone(docs, archive, tmp_path, data, capsys):
    installer.main([str(archive)])
    bad = tmp_path / "bad.zip"
    bad.write_bytes(data)
    assert installer.main([str(bad)]) == 1
    assert "Nothing was changed" in capsys.readouterr().out
    assert (docs / "claude-skydive" / "phone" / "launcher.py").is_file()
    assert not (docs / "claude-skydive" / "new").exists()


def test_a_zip_can_not_write_outside_its_folder(docs, tmp_path):
    names = ("claude-skydive-main/phone/../../../evil.txt", "claude-skydive-main/phone/..\\evil.txt", "/phone/../evil.txt", "../phone/evil/../../evil.txt")
    file = tmp_path / "evil.zip"
    file.write_bytes(project_zip({name: "evil" for name in names}))
    assert installer.main([str(file)]) == 0
    assert not [p for p in tmp_path.rglob("*") if "evil" in p.name and p != file]


def test_a_huge_zip_is_refused(docs, archive, monkeypatch, capsys):
    monkeypatch.setattr(installer, "MAX_BYTES", 1000)
    assert installer.main([str(archive)]) == 1
    assert "too big" in capsys.readouterr().out


def test_no_other_package_is_needed():
    ours = {file.stem for file in (ROOT / "phone").glob("*.py")}
    for file in (ROOT / "phone").rglob("*.py"):
        if file.name == "make_scenes.py":   # only used by developers
            continue
        for line in file.read_text("utf-8").splitlines():
            words = line.split()
            if line.startswith(("import ", "from ")) and not words[1].startswith("."):
                for name in line.removeprefix("import ").split(",") if words[0] == "import" else [words[1]]:
                    assert name.split()[0].split(".")[0] in sys.stdlib_module_names | ours, f"{file.name}: {line}"


# ---- the address ----
@pytest.mark.parametrize("typed, url", [
    ("my-hub.example", "https://my-hub.example"),
    (" https://my-hub.example/ ", "https://my-hub.example"),
    ("https://my-hub.example/some/page", "https://my-hub.example"),
    ("192.168.1.20:7860", "http://192.168.1.20:7860"),
    ("office.local:7860", "http://office.local:7860"),
    ("", None), ("two words", None), ("javascript:alert(1)", None), ("file:///etc/passwd", None),
    ("https://a.example; rm -rf ~", None), ("https://a.example/$(id)", None), ("https://a.example`id`", None),
    ("https://user:secret@a.example", None), ("https://a.example:99999", None), ("https://a.example\nid", None),
])
def test_addresses(typed, url):
    assert launcher.clean_url(typed) == url


@pytest.mark.parametrize("bad", ["https://a.example;id", "https://a.example && id", "x", "https://a.example/|id"])
def test_no_unsafe_address_reaches_the_command_line(monkeypatch, bad):
    monkeypatch.setattr(launcher.os, "system", lambda line: pytest.fail(line))
    monkeypatch.setenv("TERM_PROGRAM", "a-Shell")
    with pytest.raises(ValueError):
        launcher.open_page(bad)


def test_the_hub_opens_in_the_browser_and_the_demo_stays_in_ashell(monkeypatch):
    lines = []
    monkeypatch.setattr(launcher.os, "system", lines.append)
    monkeypatch.setenv("TERM_PROGRAM", "a-Shell")
    launcher.open_page("https://my-hub.example")
    launcher.open_page("http://127.0.0.1:8377/open/abc-_1", inside=True)
    assert lines == ["openurl https://my-hub.example", "internalbrowser http://127.0.0.1:8377/open/abc-_1"]


# ---- is it a hub ----
class Other(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.server.moved:
            self.send_response(302)
            self.send_header("Location", "https://login.example/")
        else:
            self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.mark.parametrize("moved", [False, True])
def test_another_website_is_not_a_hub(moved):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Other)
    server.moved = moved
    threading.Thread(target=server.serve_forever, daemon=True).start()
    assert launcher.check(f"http://127.0.0.1:{server.server_port}")[0] == "other"
    server.shutdown()
    server.server_close()
    result, why = launcher.check(f"http://127.0.0.1:{server.server_port}")
    assert result == "down" and why


def test_the_first_start_asks_once(docs, archive, hub):
    installer.main([str(archive)])
    first = skydive(docs, typed=f"not an address\n{hub.url}\n")
    assert "not a web address" in first.stdout and "The hub answers" in first.stdout, first.stderr
    second = skydive(docs)
    assert "Address of your hub" not in second.stdout and "The hub answers" in second.stdout
    assert skydive(docs, "check").returncode == 0


def test_check_says_when_the_hub_is_down(docs, archive):
    installer.main([str(archive)])
    assert skydive(docs, "hub", "http://127.0.0.1:9").returncode == 0
    answer = skydive(docs, "check")
    assert answer.returncode == 1 and "does not answer" in answer.stdout


# ---- the demo and the rest ----
def test_the_installed_demo_serves_the_page(docs, archive):
    installer.main([str(archive)])
    env = {"SKYDIVE_DOCUMENTS": str(docs), "SKYDIVE_LANG": "en", "PATH": "", "HOME": str(docs.parent), "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    run = subprocess.Popen([sys.executable, "-S", str(docs / "bin" / "skydive"), "demo"], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        url = run.stdout.readline().split()[-1]
        assert url.startswith("http://127.0.0.1:")
        time.sleep(0.5)
        page = urllib.request.urlopen(url, timeout=5).read()
        assert page == (ROOT / "skydive/gui/index.html").read_bytes()
        assert launcher.check(url)[0] == "ok"
        out, err = run.communicate("\n", timeout=15)
        assert run.returncode == 0 and "Demo ended" in out, err
    finally:
        run.kill()


def test_remove_asks_first(docs, archive):
    installer.main([str(archive)])
    (docs / "my-notes.txt").write_text("mine")
    assert skydive(docs, "remove", typed="\n").returncode == 1
    assert (docs / "claude-skydive").exists()
    assert skydive(docs, "remove", typed="yes\n").returncode == 0
    assert [p.name for p in docs.rglob("*") if p.is_file()] == ["my-notes.txt"]


def test_german(docs, archive):
    installer.main([str(archive)])
    assert "deinen Hub öffnen" in skydive(docs, "help", SKYDIVE_LANG="de").stdout
    assert launcher.TEXT["en"].keys() == launcher.TEXT["de"].keys()
