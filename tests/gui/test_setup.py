"""The installer page for a-Shell mini: the way through it, how it fits, and who may use its small server."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest

from test_layout import CHECK, CONTRAST
from test_phone import ROOT, project_zip

import install  # noqa: E402  (conftest puts the phone folder on the path)
import launcher  # noqa: E402
import setup_server  # noqa: E402

COMMIT = "0123456789abcdef0123456789abcdef01234567"


def archive() -> bytes:
    """GitHub writes the version into the comment of its archives."""
    data = io.BytesIO(project_zip())
    with zipfile.ZipFile(data, "a") as box:
        box.comment = COMMIT.encode()
    return data.getvalue()


@pytest.fixture
def docs(tmp_path, monkeypatch):
    folder = tmp_path / "Documents"
    folder.mkdir()
    monkeypatch.setenv("SKYDIVE_DOCUMENTS", str(folder))
    return folder


@pytest.fixture
def setup(docs, tmp_path):
    source = tmp_path / "project.zip"
    source.write_bytes(archive())
    server = setup_server.Setup(install.stage(source.read_bytes()), source=source.as_uri())
    server.source_file = source
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    yield server
    server.stop_demo()
    server.shutdown()
    server.server_close()


@pytest.fixture
def page(chromium, setup):
    opened, problems = [], []

    def open_page(size=(390, 844), language="en-US", dark=False):
        context = chromium.new_context(viewport={"width": size[0], "height": size[1]}, device_scale_factor=2, is_mobile=True, has_touch=True,
                                       locale=language, color_scheme="dark" if dark else "light")
        opened.append(context)
        page = context.new_page()
        page.set_default_timeout(6000)
        page.on("pageerror", lambda error: problems.append(str(error)))
        page.goto(setup.url)
        page.wait_for_selector(".app")
        return page
    yield open_page
    for context in opened:
        context.close()
    assert problems == []


def ask(setup, what, body=None, **headers):
    """One request to the small server, as another app on the phone could send it."""
    request = urllib.request.Request(f"http://127.0.0.1:{setup.server_port}{what}", data=None if body is None else json.dumps(body).encode(), headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def test_the_whole_way(page, setup, docs, hub):
    """Install, demo, hub address, newer version, files, delete."""
    phone = page()
    assert not (docs / "claude-skydive" / "gui").exists()          # nothing is in place before Install
    phone.click(".app")
    assert "0123456" in phone.inner_text("#page")
    phone.click("text=Install >> nth=-1")
    phone.wait_for_selector("#alert[open]")
    assert (docs / "claude-skydive" / "gui" / "index.html").is_file() and os.access(docs / "bin" / "skydive", os.X_OK)
    assert not (docs / "claude-skydive" / "new").exists()
    phone.click("text=Try the demo")
    phone.wait_for_selector(".stage-box:not(.empty)")              # the real page with its live picture
    phone.go_back()

    phone.click("[data-tab=settings]")
    phone.fill("#hub", "not an address")
    phone.click("text=Save and check")
    phone.wait_for_selector(".foot.bad:has-text('not a web address')")
    assert launcher.load() == {}
    phone.fill("#hub", hub.url)
    phone.click("text=Save and check")
    phone.wait_for_selector(".foot.good:has-text('The hub answers')")
    phone.click("[data-tab=apps]")
    phone.click(".app")
    phone.click("text=Open my hub")
    phone.wait_for_selector("text=Safari opens your hub")
    assert setup.todo.get(timeout=2) == hub.url
    phone.click("#alert button")

    phone.click(".app")
    phone.click("text=Look for a new version")
    phone.wait_for_selector("text=You already have this version")
    phone.click("[data-tab=files]")
    phone.click("text=gui")
    phone.wait_for_selector("text=index.html")

    phone.click("[data-tab=apps]")
    phone.click(".segments button >> nth=1")
    phone.click(".app")
    phone.click("#sheet .red")
    phone.click("#alert >> text=Cancel")
    assert (docs / "bin" / "skydive").exists()
    phone.click(".app")
    phone.click("#sheet .red")
    phone.click("#alert .red")
    phone.wait_for_selector("text=no longer on this phone")
    assert [p for p in docs.rglob("*") if p.is_file()] == []


def test_a_failed_download_says_so_and_changes_nothing(page, setup, docs):
    install.finish(setup.ready)
    setup.ready = None
    before = (docs / "claude-skydive" / "version.json").read_bytes()
    setup.source_file.write_bytes(b"not a zip")
    phone = page()
    phone.click("[data-tab=download]")
    phone.click("text=Get the newest version")
    phone.wait_for_selector(".bad:has-text('did not work')")
    assert (docs / "claude-skydive" / "version.json").read_bytes() == before
    assert (docs / "claude-skydive" / "gui" / "index.html").is_file() and not (docs / "claude-skydive" / "new").exists()


def test_the_page_says_when_ashell_has_stopped_it(page, setup):
    phone = page()
    phone.route("**/api/**", lambda route: route.abort())
    phone.click("[data-tab=files]")
    phone.wait_for_selector("#gone:has-text('skydive setup')")


@pytest.mark.parametrize("what, body", [("/api/state", None), ("/api/files", None), ("/api/remove", {}), ("/api/install", {}), ("/api/hub", {"url": "https://evil.example"}),
                                        ("/api/close", {}), ("/open/", None), ("/open/wrong", None)])
def test_nobody_else_on_the_phone_can_use_it(setup, docs, what, body):
    key = setup.key
    for headers in ({}, {"X-Setup-Key": "wrong"}, {"X-Setup-Key": ""}, {"X-Setup-Key": key, "Host": "evil.example"}, {"X-Setup-Key": key, "Host": f"evil.example:{setup.server_port}"}):
        status, answer = ask(setup, what, body, **headers)
        assert status == 404 and key.encode() not in answer
    assert launcher.load() == {} and setup.todo.empty() and setup.ready


@pytest.mark.parametrize("path", ["/../install.py", "/setup_server.py", "/..%2finstall.py", "/index.html", "/setup.js/../../install.py", "/"])
def test_it_gives_away_no_other_file(setup, path):
    assert ask(setup, path, **{"X-Setup-Key": setup.key})[0] == 404


def test_nonsense_does_not_break_it(setup):
    good = {"X-Setup-Key": setup.key}
    assert ask(setup, "/api/hub", ["x"], **good)[0] == 409
    assert ask(setup, "/api/hub", {"url": "https://a.example; rm -rf ~"}, **good)[0] == 409
    assert ask(setup, "/api/nothing", {}, **good)[0] == 409
    assert ask(setup, "/api/hub", {"url": "x" * 9000}, **good)[0] == 413
    assert ask(setup, "/api/demo", {}, **good)[0] == 409           # nothing is installed yet
    assert ask(setup, "/api/state", **good)[0] == 200


def look_at_everything(phone, look):
    look("ready")
    phone.click(".app")
    look("detail")
    phone.click(".big")
    phone.wait_for_selector("#alert[open]")
    look("done")
    phone.click("#alert button >> nth=0")
    phone.click(".app")
    look("menu")
    phone.click("#sheet .red")
    look("delete")
    phone.click("#alert button >> nth=0")
    phone.click("[data-tab=download]")
    look("nothing-loading")
    phone.click("#page .row.blue")
    phone.wait_for_selector("#page .good")
    look("download")
    phone.click("[data-tab=files]")
    phone.wait_for_selector(".with-icon")
    look("files")
    phone.click("[data-tab=settings]")
    phone.fill("#hub", "nonsense here")
    phone.click("#page .row.blue")
    phone.wait_for_selector(".foot.bad")
    look("settings")


@pytest.mark.parametrize("size, language, letters", [((320, 568), "de-DE", 17), ((320, 568), "de-DE", 21), ((375, 812), "de-DE", 24), ((390, 844), "en-US", 17), ((844, 390), "de-DE", 17)])
def test_it_fits(page, shot, size, language, letters):
    phone = page(size, language)
    phone.evaluate("(size) => document.styleSheets[0].insertRule(`html { font-size: ${size}px !important; }`, 0)", letters)
    found = {}

    def look(name):
        phone.wait_for_timeout(300)
        if problems := phone.evaluate(CHECK):
            found[name] = problems
        shot(phone, f"setup-{size[0]}-{letters}-{name}")
    look_at_everything(phone, look)
    assert found == {}


@pytest.mark.parametrize("dark", [False, True])
def test_everything_can_be_read(page, dark):
    phone, found = page(dark=dark), {}

    def look(name):
        phone.wait_for_timeout(300)
        if problems := phone.evaluate(CONTRAST):
            found[name] = problems
    look_at_everything(phone, look)
    assert found == {}


def test_in_ashell_the_two_lines_open_the_page(docs, tmp_path):
    """install.py alone, as it is after curl, in something that looks like a-Shell."""
    alone = docs / "install.py"
    alone.write_bytes((ROOT / "phone" / "install.py").read_bytes())
    source = tmp_path / "project.zip"
    source.write_bytes(archive())
    commands = tmp_path / "bin"
    commands.mkdir()
    (commands / "internalbrowser").write_text(f"#!/bin/sh\necho \"$1\" > '{tmp_path}/opened'\n")
    (commands / "internalbrowser").chmod(0o755)
    env = {"SKYDIVE_DOCUMENTS": str(docs), "HOME": str(tmp_path), "PATH": str(commands), "TERM_PROGRAM": "a-Shell", "LANG": "de_DE.UTF-8", "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    run = subprocess.Popen([sys.executable, "-S", str(alone), str(source)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        for _ in range(100):
            if (tmp_path / "opened").exists() and (tmp_path / "opened").read_text().strip():
                break
            time.sleep(0.1)
        url = (tmp_path / "opened").read_text().strip()
        base, key = url.split("/open/")
        assert b"setup.js" in urllib.request.urlopen(url, timeout=5).read()
        for what in ("install", "close"):
            urllib.request.urlopen(urllib.request.Request(f"{base}/api/{what}", data=b"{}", headers={"X-Setup-Key": key}), timeout=5).read()
        out, _ = run.communicate(timeout=15)
        assert run.returncode == 0 and "geschlossen" in out, out
    finally:
        run.kill()
    home = docs / "claude-skydive"
    assert json.loads((home / "version.json").read_text())["commit"] == COMMIT and not (home / "new").exists()
    said = subprocess.run([sys.executable, "-S", str(docs / "bin" / "skydive"), "help"], env=env, capture_output=True, text=True, timeout=20).stdout
    assert "skydive setup" in said


def test_both_languages_have_the_same_words():
    text = (ROOT / "phone" / "setup" / "setup.js").read_text("utf-8")
    english, german = text.split("\n  de: {")[0], text.split("\n  de: {")[1].split("\n};")[0]
    import re
    keys = [re.findall(r'(?:^|[,{]\s*|\n\s+)(?:"([\w.-]+)"|(\w+)): "', part) for part in (english, german)]
    assert sorted(a or b for a, b in keys[0]) == sorted(a or b for a, b in keys[1]) and len(keys[0]) > 60
