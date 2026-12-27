"""Lets Claude connect. The owner types the owner password once on our own page, then Claude gets a token.

The MCP SDK serves the standard parts (/authorize, /token, /register, /revoke and the metadata) and checks
PKCE. This file keeps the clients and tokens and shows the page where the owner says yes.
"""
from __future__ import annotations

import html
import secrets
import time
from urllib.parse import urlsplit

from mcp.server.auth.provider import (
    AccessToken, AuthorizationCode, AuthorizationParams, AuthorizeError, OAuthAuthorizationServerProvider,
    RefreshToken, RegistrationError, TokenError, construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from .auth import Owner
from .config import Config, is_loopback
from .store import Store, hashed

SCOPE = "screens"
SCOPES = [SCOPE, "offline_access"]
CALLBACKS = ("https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback")
ACCESS_SECONDS = 3600
REFRESH_SECONDS = 90 * 24 * 3600
REUSE_SECONDS = 120   # a refresh whose answer got lost may be tried again this long
MAX_CLIENTS = 200


class OwnerProvider(OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]):
    def __init__(self, config: Config, store: Store, owner: Owner):
        self._config, self._store, self._owner = config, store, owner
        self._asks: dict[str, tuple[OAuthClientInformationFull, AuthorizationParams, float]] = {}
        self._codes: dict[str, AuthorizationCode] = {}
        self.tell = lambda text: None  # a line for the owner's web app

    @property
    def connected(self) -> bool:
        return any(item["expires"] > time.time() for item in self._store["refresh"].values() if not item.get("used"))

    def forget_all(self) -> None:
        """Cut Claude off. It has to be connected again with the owner password."""
        for section in ("access", "refresh", "clients"):
            self._store[section].clear()
        self._codes.clear()
        self._asks.clear()
        self._store.save()

    # --- clients ---

    def _callback_ok(self, uri: str) -> bool:
        if uri in CALLBACKS:
            return True
        parts = urlsplit(uri)
        return self._config.allow_loopback_apps and parts.scheme == "http" and is_loopback(parts.hostname or "")

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        saved = self._store["clients"].get(client_id)
        return OAuthClientInformationFull.model_validate(saved["info"]) if saved else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        # Only Claude's own address can ever receive a code, so nobody else gains anything by registering.
        uris = [str(uri) for uri in client_info.redirect_uris or []]
        if not uris or not all(self._callback_ok(uri) for uri in uris):
            raise RegistrationError("invalid_redirect_uri", "This hub only connects to Claude.")
        # A public client with PKCE: there is no secret to keep.
        client_info.token_endpoint_auth_method = "none"
        client_info.client_secret = client_info.client_secret_expires_at = None
        client_info.scope = " ".join(SCOPES)
        clients = self._store["clients"]
        if len(clients) >= MAX_CLIENTS:
            in_use = {item["client"] for item in self._store["refresh"].values()}
            spare = sorted((key for key in clients if key not in in_use), key=lambda key: clients[key]["made"])
            for key in spare[: len(clients) - MAX_CLIENTS + 1]:
                del clients[key]
        clients[client_info.client_id] = {"made": time.time(), "info": client_info.model_dump(mode="json", exclude_none=True)}
        self._store.save()

    # --- the owner says yes ---

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if params.resource and params.resource.rstrip("/") != self._config.mcp_url:
            raise AuthorizeError("invalid_target", "This token would be for another server.")
        now = time.time()
        self._asks = {key: ask for key, ask in list(self._asks.items())[-200:] if ask[2] > now}
        ask_id = secrets.token_urlsafe(24)
        self._asks[ask_id] = (client, params, now + 600)
        return f"{self._config.public_url}/connect?ask={ask_id}"

    async def page(self, request: Request) -> Response:
        ask_id = request.query_params.get("ask", "")
        ask = self._asks.get(ask_id)
        if not ask or ask[2] < time.time():
            return _page("<p>This page is too old. Go back to Claude and connect again.</p>", 400)
        client, params, _ = ask
        target = str(params.redirect_uri)
        host = urlsplit(target).hostname or ""
        note, status = "", 200
        if request.method == "POST":
            if request.headers.get("origin", self._config.public_url) != self._config.public_url:
                return _page("<p>This did not come from this page.</p>", 403)
            form = await request.form()
            if form.get("answer") != "allow":
                self._asks.pop(ask_id, None)
                return RedirectResponse(construct_redirect_uri(target, error="access_denied", state=params.state), 302, {"Cache-Control": "no-store"})
            good = await self._owner.password_ok(request, str(form.get("password") or ""))
            if good and self._asks.pop(ask_id, None):
                code = secrets.token_urlsafe(32)
                self._codes[hashed(code)] = AuthorizationCode(
                    code=hashed(code), scopes=params.scopes or SCOPES, expires_at=time.time() + 120, client_id=client.client_id,
                    code_challenge=params.code_challenge, redirect_uri=params.redirect_uri,
                    redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly, resource=self._config.mcp_url, subject="owner",
                )
                return RedirectResponse(construct_redirect_uri(target, code=code, state=params.state), 302, {"Cache-Control": "no-store"})
            note, status = ("Too many wrong tries. Wait 5 minutes.", 429) if good is None else ("That password is wrong.", 403)
        warn = "<p class=warn>This sends the access to a program on this device, not to the Claude app.</p>" if is_loopback(host) else ""
        return _page(
            f"""<p><b>{html.escape((client.client_name or 'An app')[:60])}</b> wants to see and control your screens.
            The access goes to <b>{html.escape(host)}</b>.</p>{warn}
            <p>Only go on if you just added this connector yourself. Claude still asks you before risky steps, and you can stop it at any time.</p>
            <form method=post><label>Owner password<input type=password name=password autocomplete=current-password autofocus></label>
            <p class=warn role=alert>{html.escape(note)}</p>
            <button name=answer value=allow>Connect Claude</button><button name=answer value=deny class=quiet formnovalidate>Cancel</button></form>""",
            status, form_targets=f"{urlsplit(target).scheme}://{urlsplit(target).netloc}",
        )

    # --- codes and tokens ---

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str) -> AuthorizationCode | None:
        now = time.time()
        self._codes = {key: code for key, code in self._codes.items() if code.expires_at > now}
        return self._codes.get(hashed(authorization_code))

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode) -> OAuthToken:
        if self._codes.pop(authorization_code.code, None) is None:
            raise TokenError("invalid_grant", "This code was already used.")
        self.tell(f"{(client.client_name or 'An app')[:60]} was connected with the owner password")
        return self._issue(client.client_id, authorization_code.scopes, secrets.token_hex(8))

    def _issue(self, client_id: str, scopes: list[str], family: str) -> OAuthToken:
        access, refresh, now = secrets.token_urlsafe(32), secrets.token_urlsafe(32), time.time()
        item = {"client": client_id, "scopes": scopes, "family": family}
        self._store["access"][hashed(access)] = {**item, "expires": now + ACCESS_SECONDS}
        self._store["refresh"][hashed(refresh)] = {**item, "expires": now + REFRESH_SECONDS}
        self._store.save()
        return OAuthToken(access_token=access, token_type="Bearer", expires_in=ACCESS_SECONDS, scope=" ".join(scopes), refresh_token=refresh)

    def _drop_family(self, family: str) -> None:
        for section in ("access", "refresh"):
            self._store.data[section] = {key: item for key, item in self._store[section].items() if item["family"] != family}
        self._store.save()

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        item = self._store["refresh"].get(hashed(refresh_token))
        if not item or item["client"] != client.client_id:
            return None
        if item.get("used", time.time()) < time.time() - REUSE_SECONDS:
            self._drop_family(item["family"])  # an old token came back: it may be stolen
            return None
        return RefreshToken(token=hashed(refresh_token), client_id=item["client"], scopes=item["scopes"], expires_at=int(item["expires"]))

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]) -> OAuthToken:
        item = self._store["refresh"].get(refresh_token.token)
        if not item:
            raise TokenError("invalid_grant", "This refresh token is not valid.")
        item.setdefault("used", time.time())
        return self._issue(client.client_id, scopes, item["family"])

    async def load_access_token(self, token: str) -> AccessToken | None:
        item = self._store["access"].get(hashed(token))
        if not item or item["expires"] < time.time():
            return None
        return AccessToken(token=hashed(token), client_id=item["client"], scopes=item["scopes"], expires_at=int(item["expires"]), resource=self._config.mcp_url, subject="owner")

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        item = self._store["access"].get(token.token) or self._store["refresh"].get(token.token)
        if item:
            self._drop_family(item["family"])
            self.tell("Claude gave its access back")


def _page(body: str, status: int = 200, form_targets: str = "") -> Response:
    style = """body{font:17px -apple-system,system-ui,sans-serif;margin:0;background:#f2f2f7;color:#111}main{max-width:26em;margin:8vh auto;padding:20px;background:#fff;border-radius:14px}
    input,button{display:block;box-sizing:border-box;width:100%;font:inherit;padding:14px;margin:8px 0;border-radius:12px;border:1px solid #c6c6c8}button{background:#0a62d0;color:#fff;border:0;font-weight:600}
    .quiet{background:#e5e5ea;color:#111}.warn{color:#b00020}@media(prefers-color-scheme:dark){body{background:#000;color:#eee}main{background:#1c1c1e}input{background:#2c2c2e;color:#eee}.quiet{background:#3a3a3c;color:#eee}.warn{color:#ff8a80}}"""
    nonce = secrets.token_urlsafe(12)
    return HTMLResponse(
        f'<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Connect Claude</title><style nonce="{nonce}">{style}</style><main><h1>Claude Skydive</h1>{body}</main></html>',
        status,
        {
            "Cache-Control": "no-store", "Referrer-Policy": "same-origin", "X-Frame-Options": "DENY",
            "Content-Security-Policy": f"default-src 'none'; style-src 'nonce-{nonce}'; form-action 'self' {form_targets}; frame-ancestors 'none'; base-uri 'none'",
        },
    )
