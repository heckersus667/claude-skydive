"""The owner's side: login, API, both sockets and pairing, over a real port."""
import asyncio
import json
import subprocess
import sys

import httpx
import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from helpers import PASSWORD, middle, serving, tap
from skydive.host import GiveUp, Host, Tokens, socket_url
from skydive.hub.config import Config, ConfigError
from skydive.hub.store import Store
from skydive.screens.fake import FakeScreen
from skydive.screens.wire import unpack
from skydive.types import Action


def ws(config, path):
    return config.public_url.replace("http", "ws") + path


async def until(check, seconds=5):
    async with asyncio.timeout(seconds):
        while not check():
            await asyncio.sleep(0.02)


# --- start ---


@pytest.mark.parametrize("given", [
    {"host": "0.0.0.0"}, {"public_url": "https://hub.example.com"},
    {"host": "0.0.0.0", "password": "short"}, {"public_url": "http://hub.example.com", "password": PASSWORD},
    {"public_url": "https://hub.example.com/path", "password": PASSWORD},
])
def test_it_refuses_an_unsafe_start(given, tmp_path):
    with pytest.raises(ConfigError):
        Config(data=tmp_path, **given)


def test_the_program_itself_refuses(tmp_path):
    run = subprocess.run([sys.executable, "-m", "skydive.hub", "--host", "0.0.0.0", "--data", str(tmp_path)], capture_output=True, text=True, timeout=30, env={"PATH": "/usr/bin"})
    assert run.returncode == 2 and "password" in run.stderr


def test_the_default_is_this_computer_only(tmp_path):
    config = Config(data=tmp_path)
    assert config.host == "127.0.0.1" and not config.public and len(config.password) >= 12


def test_it_knows_its_address_on_common_hosts(tmp_path):
    env = {"SKYDIVE_PASSWORD": PASSWORD, "SKYDIVE_DATA": str(tmp_path)}
    space = Config.from_env({**env, "SPACE_HOST": "me-hub.hf.space", "SKYDIVE_HOST": "0.0.0.0"})
    assert space.mcp_url == "https://me-hub.hf.space/mcp" and space.trust_proxy
    code = Config.from_env({**env, "CODESPACE_NAME": "blue-fox", "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": "app.github.dev"})
    assert code.mcp_url == "https://blue-fox-7860.app.github.dev/mcp" and code.host == "127.0.0.1"
    with pytest.raises(ConfigError):
        Config.from_env({"SPACE_HOST": "me-hub.hf.space"})
    assert Config.from_env({**env, "SKYDIVE_FLY_SECONDS": "9999"}).fly_seconds == 180


def test_the_model_runner(tmp_path):
    """Files come over https only, and llama-server listens on this computer only."""
    from skydive.hub.local_model import LocalModel, wanted

    assert not wanted({})
    model = LocalModel(tmp_path, {"SKYDIVE_MODEL_URL": "http://example.com/a.gguf"})
    with pytest.raises(ValueError):
        model._files()
    command = model.command(tmp_path / "a.gguf", tmp_path / "b.gguf")
    assert command[command.index("--host") + 1] == "127.0.0.1" and "--mmproj" in command


async def test_the_model_ends_with_the_hub(config, pilot, tmp_path):
    from hashlib import sha256

    from skydive.hub.local_model import LocalModel

    url = "https://example.com/a.gguf"  # "downloaded" already, so nothing is fetched
    program = tmp_path / "llama-server"
    program.write_text("#!/bin/sh\nexec sleep 60\n")
    program.chmod(0o755)
    (tmp_path / f"{sha256(url.encode()).hexdigest()[:12]}-a.gguf").write_text("x")
    model = LocalModel(tmp_path, {"SKYDIVE_MODEL_URL": url, "SKYDIVE_LLAMA_SERVER": str(program)})
    async with serving(config, pilot, model=model):
        await until(lambda: model._process)
        assert model._process.poll() is None
    await until(lambda: model._process.poll() is not None)


# --- login ---


async def test_login_cookie_and_logout(web, config):
    assert (await web.get("/api/state")).status_code == 401
    assert (await web.post("/api/login", json={"password": "wrong"})).status_code == 401
    answer = await web.post("/api/login", json={"password": PASSWORD})
    cookie = answer.headers["set-cookie"]
    assert "sd_session=" in cookie and "HttpOnly" in cookie and "samesite=strict" in cookie.lower() and "Secure" not in cookie
    state = (await web.get("/api/state")).json()
    assert set(state) == {"version", "mode", "stopped", "screens", "pilot", "claude", "approvals"} and state["mode"] == "ask"
    saved = (config.data / "hub.json").read_text()
    assert web.cookies["sd_session"] not in saved and PASSWORD not in saved
    old = dict(web.cookies)
    await web.post("/api/logout", json={})
    async with httpx.AsyncClient(base_url=config.public_url, cookies=old) as thief:
        assert (await thief.get("/api/state")).status_code == 401


async def test_a_new_password_ends_logins_and_cuts_claude_off(owner, config, app):
    from skydive.hub.auth import Owner

    app.state.store = Store(config.data)
    app.state.store["refresh"]["x"] = {"client": "c", "scopes": [], "family": "f", "expires": 9e9}
    assert app.state.store["sessions"]
    Owner(config, app.state.store)
    assert app.state.store["sessions"] and app.state.store["refresh"]  # the same password changes nothing
    Owner(Config(data=config.data, password="another long password"), app.state.store)
    assert not app.state.store["sessions"] and not app.state.store["refresh"]
    assert "another long password" not in (config.data / "hub.json").read_text()


async def test_the_cookie_is_secure_behind_https(web):
    answer = await web.post("/api/login", json={"password": PASSWORD}, headers={"X-Forwarded-Proto": "https"})
    assert "Secure" in answer.headers["set-cookie"]


async def test_guessing_is_slowed_down(web):
    codes = [(await web.post("/api/login", json={"password": f"wrong {n}"})).status_code for n in range(7)]
    assert codes == [401] * 5 + [429] * 2
    assert (await web.post("/api/login", json={"password": PASSWORD})).status_code == 429


async def test_other_sites_can_not_use_the_api(owner, config):
    evil = {"Origin": "https://evil.example"}
    assert (await owner.post("/api/stop", json={}, headers=evil)).status_code == 403
    assert (await owner.post("/api/stop", content="{}", headers={"Content-Type": "text/plain"})).status_code == 409
    cookie = f"sd_session={owner.cookies['sd_session']}"
    with pytest.raises((ConnectionClosed, InvalidStatus)):
        async with connect(ws(config, "/ws/gui"), additional_headers={"Cookie": cookie}, origin="https://evil.example", proxy=None) as line:
            await line.recv()


async def test_nothing_works_without_login(web):
    for method, path in [("POST", "/api/settings"), ("POST", "/api/stop"), ("POST", "/api/resume"), ("POST", "/api/approvals/x"), ("POST", "/api/screens"),
                         ("DELETE", "/api/screens/x"), ("POST", "/api/pair"), ("POST", "/api/act"), ("POST", "/api/fly"), ("GET", "/api/connector"), ("POST", "/api/claude/disconnect")]:
        assert (await web.request(method, path, json={})).status_code == 401, path


# --- API ---


async def test_the_owner_uses_the_api(owner, hub, screen, pilot, config):
    frame = await screen.look()
    x, y = middle(frame, "Buy now")
    assert (await owner.post("/api/act", json={"screen": "fake", "action": {"action": "tap", "x": x, "y": y}})).json() == {"ok": True}
    assert len(screen.done) == 1  # the owner's own tap needs no question
    assert (await owner.post("/api/act", json={"screen": "fake", "action": {"action": "tap", "x": 5000, "y": 1}})).status_code == 400
    assert (await owner.post("/api/act", json={"screen": "nope", "action": {"action": "tap", "x": 5, "y": 1}})).status_code == 400
    pilot.script = {"Tap Settings": [tap("Settings")]}
    flown = (await owner.post("/api/fly", json={"screen": "fake", "steps": ["Tap Settings"]})).json()
    assert flown["status"] == "done" and flown["ok"] and screen.page == "Settings"
    assert (await owner.post("/api/settings", json={"mode": "auto"})).status_code == 200 and hub.mode == "auto"
    assert (await owner.post("/api/settings", json={"mode": "wild"})).status_code == 409
    assert (await owner.get("/api/connector")).json() == {"url": config.public_url + "/mcp"}
    await owner.post("/api/stop", json={})
    assert (await owner.get("/api/state")).json()["stopped"] is True
    assert (await owner.post("/api/fly", json={"screen": "fake", "steps": ["Tap Home"]})).json()["status"] == "stopped"
    await owner.post("/api/resume", json={})
    assert Store(config.data)["settings"]["mode"] == "auto"


async def test_a_browser_is_added_and_removed_with_its_logins(owner, hub, config):
    added = (await owner.post("/api/screens", json={"kind": "browser", "name": "  Shop\n ", "url": "example.com"})).json()
    folder = config.data / "browsers" / added["id"]
    folder.mkdir(parents=True)
    (folder / "cookies").write_text("x")
    (screen,) = (await owner.get("/api/state")).json()["screens"]
    assert screen["name"] == "Shop" and screen["kind"] == "browser" and Store(config.data)["browsers"]
    assert (await owner.request("DELETE", f"/api/screens/{added['id']}")).status_code == 200
    assert not folder.exists() and not hub.slots and not Store(config.data)["browsers"]
    for wrong in ({"kind": "desktop", "name": "x"}, {"kind": "browser"}, {"kind": "browser", "name": "x", "url": "file:///etc/passwd"}):
        assert (await owner.post("/api/screens", json=wrong)).status_code in (400, 409)


async def test_huge_requests_are_cut_off(web, config):
    assert (await web.post("/api/login", content=b"x" * 2_000_000, headers={"Content-Type": "application/json"})).status_code == 413
    sent = 0

    async def endless():
        nonlocal sent
        while sent < 50_000_000:
            sent += 65536
            yield b"x" * 65536
    try:
        answer = await web.post("/register", content=endless(), headers={"Content-Type": "application/json"})
        assert answer.status_code >= 400
    except httpx.TransportError:
        pass
    assert (await web.get("/health")).status_code == 200


async def test_the_owner_answers_a_question(owner, hub, slot, screen):
    from skydive.hub.flight import act

    frame = slot.give(await hub.look(slot))
    report = await act(hub, slot, Action("tap", *middle(frame, "Buy now")), frame.id)
    (question,) = (await owner.get("/api/state")).json()["approvals"]
    assert question["id"] == report.approval_id and set(question) == {"id", "screen", "text", "action", "ts"}
    assert (await owner.post(f"/api/approvals/{question['id']}", json={"allow": "yes"})).status_code == 409
    done = (await owner.post(f"/api/approvals/{question['id']}", json={"allow": True})).json()
    assert done["done"] and len(screen.done) == 1
    assert (await owner.post(f"/api/approvals/{question['id']}", json={"allow": True})).status_code == 409


async def test_the_web_app_is_served_with_strict_headers(web):
    from skydive.hub.app import GUI

    if not (GUI / "index.html").exists():
        pytest.skip("the web app is not there yet")
    page = await web.get("/")
    assert page.status_code == 200 and "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert (await web.get("/../types.py")).status_code == 404 and (await web.get("/%2e%2e/types.py")).status_code == 404


# --- the picture stream ---


async def test_the_web_app_sees_state_events_and_new_pictures_only(owner, hub, slot, screen, config):
    cookie = f"sd_session={owner.cookies['sd_session']}"
    texts, frames = [], []
    async with connect(ws(config, "/ws/gui"), additional_headers={"Cookie": cookie}, origin=config.public_url, proxy=None) as line:
        async def read():
            async for message in line:
                frames.append(unpack(message)) if isinstance(message, bytes) else texts.append(json.loads(message))
        reader = asyncio.create_task(read())
        await line.send(json.dumps({"type": "watch", "screen": "fake"}))
        await until(lambda: frames)
        header, jpeg = frames[0]
        assert header == {"screen": "fake", "frame_id": header["frame_id"], "w": 390, "h": 844, "mime": "image/jpeg"} and jpeg[:2] == b"\xff\xd8"
        await asyncio.sleep(1.5)
        assert len(frames) == 1  # nothing changed, so nothing was sent
        screen.page = "Settings"
        await until(lambda: len(frames) == 2)
        hub.event("fake", "claude", "Looked")
        await until(lambda: any(t["type"] == "event" for t in texts))
        assert any(t["type"] == "state" for t in texts)
        reader.cancel()
    await until(lambda: slot.streamer.done(), 4)  # nobody watches, so nobody looks


async def test_the_socket_needs_a_login(web, config):
    with pytest.raises((ConnectionClosed, InvalidStatus)):
        async with connect(ws(config, "/ws/gui"), origin=config.public_url, proxy=None) as line:
            await line.recv()


# --- another computer ---


async def test_a_computer_pairs_works_and_comes_back(owner, hub, config, tmp_path):
    pair = (await owner.post("/api/pair", json={"kind": "desktop", "name": "Office PC"})).json()
    assert pair["expires_in"] == 600 and pair["code"] in pair["command"] and config.public_url in pair["command"]
    far, tokens, said = FakeScreen(id="far", kind="desktop"), Tokens(tmp_path / "host.json"), []
    url = socket_url(config.public_url)
    task = asyncio.create_task(Host(far, url, code=pair["code"], tokens=tokens, say=said.append).run())
    await until(lambda: said)
    (slot,) = [s for s in hub.slots.values() if s.screen.kind == "desktop"]
    await until(lambda: slot.online)
    frame = await hub.look(slot)
    assert frame.width == 390 and [e.label for e in frame.elements] == ["Settings", "Search", "Buy now", "Password"] and frame.elements[3].secret
    await hub.perform(slot, Action("tap", *middle(frame, "Search")), "claude")
    await hub.perform(slot, Action("type", text="Käse 😀 größe"), "claude")
    assert far.typed == {"Search": "Käse 😀 größe"}

    # Stop reaches a step that is running over there.
    far.slow = 20
    halted = []
    far.halt = lambda: halted.append(True)
    job = asyncio.create_task(hub.job(slot, hub.perform(slot, Action("tap", *middle(frame, "Settings")), "claude")))
    await asyncio.sleep(0.3)
    hub.stop(None, "you")
    with pytest.raises(Exception):
        await asyncio.wait_for(job, 2)
    await until(lambda: halted)
    hub.resume(None)

    task.cancel()
    await until(lambda: not slot.online)
    assert (await owner.get("/api/state")).json()["screens"][0]["online"] is False
    far.slow = 0
    again = asyncio.create_task(Host(far, url, code=None, tokens=tokens, say=said.append).run())
    await until(lambda: slot.online)
    again.cancel()
    # The same code does not work a second time.
    with pytest.raises(GiveUp):
        await Host(far, url, code=pair["code"], tokens=Tokens(tmp_path / "other.json"), say=said.append).run()
    # The token on disk is not the one in the hub's file.
    token = next(iter(json.loads((tmp_path / "host.json").read_text()).values()))
    assert token not in (config.data / "hub.json").read_text()


async def test_a_wrong_code_is_refused(app, config, tmp_path):
    with pytest.raises(GiveUp):
        await Host(FakeScreen(kind="desktop"), socket_url(config.public_url), code="AAAAAAAA", tokens=Tokens(tmp_path / "x.json"), say=print).run()


def test_the_host_wants_https_outside_the_home_network():
    assert socket_url("https://hub.example.com") == "wss://hub.example.com/ws/host"
    assert socket_url("http://192.168.1.5:7860") == "ws://192.168.1.5:7860/ws/host"
    with pytest.raises(GiveUp):
        socket_url("http://hub.example.com")
