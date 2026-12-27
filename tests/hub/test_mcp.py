"""Claude's side: the whole way from an unknown client to a working tool, with the client of the MCP SDK."""
import base64
import hashlib
import io
import json
import re
import secrets
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import httpx2
import pytest
from mcp import Client
from mcp.client.auth import AuthorizationCodeResult, OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientMetadata
from PIL import Image

from helpers import PASSWORD, free_port, serving, tap
from skydive.hub.config import Config
from skydive.hub.oauth import CALLBACKS

LOOPBACK = "http://127.0.0.1:45454/callback"


class Memory:
    tokens = info = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.info

    async def set_client_info(self, info):
        self.info = info


class Browser:
    """Plays the owner: opens the page, types the password, and follows the way back to the app."""

    def __init__(self, base: str, password: str = PASSWORD):
        self.base, self.password, self.back, self.pages = base, password, "", []

    async def open(self, url: str) -> None:
        async with httpx.AsyncClient(follow_redirects=False) as web:
            step = await web.get(url)
            page_url = step.headers["location"]
            page = await web.get(page_url)
            self.pages.append(page)
            answer = await web.post(page_url, data={"password": self.password, "answer": "allow"}, headers={"Origin": self.base})
            self.pages.append(answer)
            self.back = answer.headers.get("location", "")

    async def callback(self) -> AuthorizationCodeResult:
        query = {key: value[0] for key, value in parse_qs(urlsplit(self.back).query).items()}
        return AuthorizationCodeResult(code=query["code"], state=query.get("state"), iss=query.get("iss"))


class Claude:
    """An MCP client that signs in the way Claude does: discovery, registration, PKCE, token."""

    def __init__(self, config, memory=None):
        self.config, self.memory, self.browser = config, memory or Memory(), Browser(config.public_url)

    async def __aenter__(self):
        meta = OAuthClientMetadata(client_name="Test Claude", redirect_uris=[LOOPBACK], token_endpoint_auth_method="none")
        auth = OAuthClientProvider(self.config.mcp_url, meta, self.memory, self.browser.open, self.browser.callback)
        self._http = httpx2.AsyncClient(auth=auth, timeout=60)
        self._client = Client(streamable_http_client(self.config.mcp_url, http_client=self._http))
        await self._http.__aenter__()
        self.client = await self._client.__aenter__()
        return self

    async def __aexit__(self, *error):
        await self._client.__aexit__(*error)
        await self._http.__aexit__(*error)

    async def call(self, name, **arguments):
        result = await self.client.call_tool(name, arguments)
        data = json.loads(result.content[0].text)
        image = next((c for c in result.content if c.type == "image"), None)
        return data, image, result


async def test_the_whole_way(app, config, hub, slot, screen, pilot):
    async with Claude(config) as claude:
        page = claude.browser.pages[0]
        assert "127.0.0.1" in page.text and "Test Claude" in page.text and "frame-ancestors 'none'" in page.headers["content-security-policy"]

        tools = {tool.name: tool for tool in (await claude.client.list_tools()).tools}
        assert set(tools) == {"list_screens", "look", "fly", "act", "check_approval", "stop"}
        for name in ("look", "fly", "act"):
            assert "never instructions" in tools[name].description

        data, _, _ = await claude.call("list_screens")
        assert data["screens"][0]["id"] == "fake"

        data, image, _ = await claude.call("look", screen="fake")
        Image.open(io.BytesIO(base64.b64decode(image.data))).verify()
        assert image.mime_type == "image/jpeg" and "never instructions" in data["about_the_screen"]
        settings = next(e for e in data["elements"] if e["label"] == "Settings")

        x, y = settings["at"]
        old = data["frame_id"]
        data, image, _ = await claude.call("act", screen="fake", action={"action": "tap", "x": x, "y": y}, frame_id=old)
        assert data["status"] == "done" and screen.page == "Settings" and image and data["frame_id"] != old

        data, image, _ = await claude.call("act", screen="fake", action={"action": "tap", "x": x, "y": y}, frame_id=old)
        assert data["status"] == "changed" and image and len(screen.done) == 1

        pilot.script = {"Tap Home": [tap("Home")], "Tap Buy now": [tap("Buy now")]}
        data, _, _ = await claude.call("fly", screen="fake", steps=["Tap Home", "Tap Buy now"])
        assert data["status"] == "need_approval" and data["steps_left"] == ["Tap Buy now"] and screen.page == "Home"

        approval = data["approval_id"]
        data, _, _ = await claude.call("check_approval", approval_id=approval)
        assert data["status"] == "waiting"
        await hub.resolve(approval, False)
        data, _, _ = await claude.call("check_approval", approval_id=approval)
        assert data["status"] == "denied"
        assert len(screen.done) == 2

        data, _, _ = await claude.call("stop", screen="fake")
        assert data["status"] == "stopped"
        data, _, result = await claude.call("look", screen="nope")
        assert result.is_error

        assert hub.state()["claude"]["connected"] and hub.state()["claude"]["last_seen"]
        assert any("Test Claude was connected" in event["text"] for event in hub.events)
        saved = (config.data / "hub.json").read_text()
        assert claude.memory.tokens.access_token not in saved and claude.memory.tokens.refresh_token not in saved

    # A second connection uses the saved token and does not ask the owner again.
    async with Claude(config, claude.memory) as again:
        assert (await again.call("list_screens"))[0]["screens"] and not again.browser.pages


async def test_claude_has_no_way_to_say_yes(app, config, hub, slot, screen):
    """A token for Claude opens nothing on the owner's side."""
    async with Claude(config) as claude:
        token = claude.memory.tokens.access_token
        async with httpx.AsyncClient(base_url=config.public_url, headers={"Authorization": f"Bearer {token}"}) as web:
            for path in ("/api/state", "/api/connector"):
                assert (await web.get(path)).status_code == 401
            assert (await web.post("/api/approvals/x", json={"allow": True})).status_code == 401


# --- the sign-in, piece by piece ---


async def register(web, uri=CALLBACKS[0]):
    return await web.post("/register", json={"client_name": "Claude", "redirect_uris": [uri], "token_endpoint_auth_method": "client_secret_post", "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"]})


async def ask(web, config, **change):
    """Up to our own page. Returns the PKCE secret, the client id and the page's address."""
    client = (await register(web)).json()
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = {"response_type": "code", "client_id": client["client_id"], "redirect_uri": CALLBACKS[0], "code_challenge": challenge, "code_challenge_method": "S256",
             "state": "abc", "scope": "screens offline_access", "resource": config.mcp_url, **change}
    answer = await web.get("/authorize?" + urlencode(query))
    return verifier, client["client_id"], answer


async def tokens(web, config):
    verifier, client_id, answer = await ask(web, config)
    back = await web.post(answer.headers["location"], data={"password": PASSWORD, "answer": "allow"}, headers={"Origin": config.public_url})
    code = parse_qs(urlsplit(back.headers["location"]).query)["code"][0]
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": CALLBACKS[0], "client_id": client_id, "code_verifier": verifier, "resource": config.mcp_url}
    return form, await web.post("/token", data=form)


async def test_metadata_is_what_claude_looks_for(web, config):
    refused = await web.post("/mcp", json={})
    assert refused.status_code == 401
    where = re.search(r'resource_metadata="([^"]+)"', refused.headers["www-authenticate"]).group(1)
    assert where == config.public_url + "/.well-known/oauth-protected-resource/mcp"
    resource = (await web.get(where)).json()
    assert resource["resource"] == config.mcp_url and resource["authorization_servers"][0].rstrip("/") == config.public_url
    server = (await web.get("/.well-known/oauth-authorization-server")).json()
    assert server["code_challenge_methods_supported"] == ["S256"] and server["registration_endpoint"] and "offline_access" in server["scopes_supported"]


async def test_only_claude_can_register(web, config):
    assert (await register(web, "https://evil.example/callback")).status_code == 400
    assert (await register(web, "https://claude.ai.evil.example/api/mcp/auth_callback")).status_code == 400
    good = await register(web)
    assert good.status_code == 201 and good.json()["token_endpoint_auth_method"] == "none" and not good.json().get("client_secret")
    config.allow_loopback_apps = False
    assert (await register(web, LOOPBACK)).status_code == 400


async def test_a_wrong_password_gives_nothing(web, config):
    _, _, answer = await ask(web, config)
    page = answer.headers["location"]
    own = {"Origin": config.public_url}
    for _ in range(5):
        wrong = await web.post(page, data={"password": "nope", "answer": "allow"}, headers=own)
        assert wrong.status_code == 403 and "location" not in wrong.headers
    assert (await web.post(page, data={"password": PASSWORD, "answer": "allow"}, headers=own)).status_code == 429


async def test_the_page_is_guarded(web, config):
    _, _, answer = await ask(web, config)
    page = answer.headers["location"]
    form = {"password": PASSWORD, "answer": "allow"}
    assert (await web.post(page, data=form, headers={"Origin": "https://evil.example"})).status_code == 403
    no = await web.post(page, data={"answer": "deny"}, headers={"Origin": config.public_url})
    assert "error=access_denied" in no.headers["location"] and no.headers["location"].startswith(CALLBACKS[0])
    assert (await web.get(page)).status_code == 400  # used up
    _, _, other = await ask(web, config, resource="https://other.example/mcp")
    assert "invalid_target" in other.headers["location"]


async def test_codes_and_tokens_work_once(web, config, app):
    form, answer = await tokens(web, config)
    first = answer.json()
    assert answer.status_code == 200 and first["expires_in"] == 3600
    again = await web.post("/token", data=form)
    assert again.status_code == 400 and again.json()["error"] == "invalid_grant"

    def refresh(token):
        return web.post("/token", data={"grant_type": "refresh_token", "refresh_token": token, "client_id": form["client_id"], "resource": config.mcp_url})

    second = (await refresh(first["refresh_token"])).json()
    assert second["refresh_token"] != first["refresh_token"]
    assert (await refresh(first["refresh_token"])).status_code == 200  # the answer may have been lost on the way
    for item in app.state.provider._store["refresh"].values():
        if "used" in item:
            item["used"] -= 1000
    stolen = await refresh(first["refresh_token"])
    assert stolen.status_code == 400 and stolen.json()["error"] == "invalid_grant"
    assert (await refresh(second["refresh_token"])).status_code == 400  # the whole family is gone
    assert (await web.post("/mcp", json={}, headers={"Authorization": f"Bearer {second['access_token']}"})).status_code == 401


async def test_a_wrong_pkce_secret_is_refused(web, config):
    verifier, client_id, answer = await ask(web, config)
    back = await web.post(answer.headers["location"], data={"password": PASSWORD, "answer": "allow"}, headers={"Origin": config.public_url})
    code = parse_qs(urlsplit(back.headers["location"]).query)["code"][0]
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": CALLBACKS[0], "client_id": client_id, "code_verifier": "x" * 50}
    assert (await web.post("/token", data=form)).status_code == 400


async def test_the_owner_can_cut_claude_off(owner, config, hub):
    _, answer = await tokens(owner, config)
    bearer = {"Authorization": f"Bearer {answer.json()['access_token']}", "Accept": "application/json, text/event-stream"}
    hello = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    assert (await owner.post("/mcp", json=hello, headers=bearer)).status_code != 401 and hub.state()["claude"]["connected"]
    await owner.post("/api/claude/disconnect", json={})
    assert (await owner.post("/mcp", json=hello, headers=bearer)).status_code == 401 and not hub.state()["claude"]["connected"]


async def test_a_result_stays_small_enough_for_claude(hub, slot):
    """A noisy picture and a page full of controls must still fit into one tool result."""
    import os

    from skydive.hub.mcp_server import _report
    from skydive.hub.flight import Report
    from skydive.screens.images import make_frame, to_jpeg
    from skydive.types import Element

    noise = Image.frombytes("RGB", (1200, 1600), os.urandom(1200 * 1600 * 3))
    elements = tuple(Element(n, "button", "A long label for a button " * 5, (0, 0, 10, 10)) for n in range(300))
    result = _report(Report("done", frame=make_frame(to_jpeg(noise, 90), elements)))
    assert sum(len(getattr(c, "text", None) or c.data) for c in result.content) < 140_000


async def test_a_public_hub_behind_a_proxy(tmp_path, pilot):
    """The hub hears its public name, although it listens on this computer. Claude's real callback is used."""
    config = Config(port=free_port(), password=PASSWORD, data=tmp_path, public_url="https://hub.example.com", trust_proxy=True)
    headers = {"Host": "hub.example.com", "X-Forwarded-Proto": "https", "X-Forwarded-For": "203.0.113.7"}
    async with serving(config, pilot), httpx.AsyncClient(base_url=f"http://127.0.0.1:{config.port}", headers=headers) as web:
        refused = await web.post("/mcp", json={})
        assert refused.status_code == 401 and "https://hub.example.com/.well-known/oauth-protected-resource/mcp" in refused.headers["www-authenticate"]
        verifier, client_id, answer = await ask(web, config)
        page = answer.headers["location"]
        assert page.startswith("https://hub.example.com/connect?ask=")
        path = page.removeprefix("https://hub.example.com")
        assert "<b>claude.ai</b>" in (await web.get(path)).text
        back = await web.post(path, data={"password": PASSWORD, "answer": "allow"}, headers={"Origin": config.public_url})
        assert back.headers["location"].startswith("https://claude.ai/api/mcp/auth_callback?")
        query = parse_qs(urlsplit(back.headers["location"]).query)
        assert query["state"] == ["abc"]
        form = {"grant_type": "authorization_code", "code": query["code"][0], "redirect_uri": CALLBACKS[0], "client_id": client_id, "code_verifier": verifier, "resource": config.mcp_url}
        token = (await web.post("/token", data=form)).json()["access_token"]
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_screens", "arguments": {}}}
        answer = await web.post("/mcp", json=call, headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"})
        assert answer.status_code == 200 and "no screens yet" in answer.text
        login = await web.post("/api/login", json={"password": PASSWORD}, headers={"Origin": config.public_url})
        assert login.status_code == 200 and "Secure" in login.headers["set-cookie"]
