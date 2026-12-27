"""Puts everything into one web app: the web app's files, the API, the sockets, OAuth and /mcp."""
from __future__ import annotations

import contextlib
import logging
from pathlib import Path
from urllib.parse import urlsplit

from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import HTTPConnection
from starlette.responses import PlainTextResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles

from ..types import Pilot
from . import api
from .auth import Owner
from .config import Config, is_loopback
from .core import Hub
from .local_model import LocalModel
from .mcp_server import make_server
from .oauth import OwnerProvider
from .sockets import gui_socket, host_socket
from .store import Store

GUI = Path(__file__).parent.parent / "gui"
_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob: data:; connect-src 'self' ws: wss:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Cache-Control": "no-cache",
}


class SmallBodies:
    """Ends requests with a huge body before anything reads them into memory."""

    def __init__(self, app, limit: int = 1024 * 1024):
        self.app, self.limit = app, limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        size = dict(scope["headers"]).get(b"content-length", b"0")
        if not size.isdigit() or int(size) > self.limit:
            return await PlainTextResponse("Too large", 413)(scope, receive, send)
        got = 0

        async def counted():
            nonlocal got
            message = await receive()
            got += len(message.get("body", b""))
            return message if got <= self.limit else {"type": "http.disconnect"}

        await self.app(scope, counted, send)


class GuiFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        for name, value in _HEADERS.items():
            response.headers.setdefault(name, value)
        return response


def make_app(config: Config, pilot: Pilot, store: Store | None = None, hub: Hub | None = None, model: LocalModel | None = None) -> Starlette:
    store = store or Store(config.data)
    owner = Owner(config, store)
    provider = OwnerProvider(config, store, owner)
    hub = hub or Hub(config, store, pilot)
    hub.claude_connected = lambda: provider.connected

    def tell(text: str) -> None:
        hub.event(None, "hub", text)
        hub.changed()

    provider.tell = tell
    server = make_server(hub, provider)
    loopback = is_loopback(config.public_host) and is_loopback(config.host)
    mcp_app = server.streamable_http_app(
        # Every call stands alone, so a restart of the hub does not break Claude's connection.
        stateless_http=True,
        transport_security=TransportSecuritySettings(
            # Proxies in front of a public hub may change the Host header; there the token is the guard.
            validate_host=loopback, allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*"],
            allowed_origins=[config.public_url, "https://claude.ai", "https://claude.com"],
        ),
    )

    def same_site(connection: HTTPConnection) -> bool:
        """Browsers send Origin with every POST and every WebSocket. Another site's page is refused."""
        origin = connection.headers.get("origin")
        if origin is None:
            return "websocket" != connection.scope["type"]
        return origin == config.public_url or urlsplit(origin).netloc == connection.headers.get("host")

    @contextlib.asynccontextmanager
    async def life(app):
        async with server.session_manager.run():
            await hub.start()
            if model:
                model.start()
            try:
                yield
            finally:
                if model:
                    model.stop()
                await hub.close()

    async def health(request):
        return PlainTextResponse("ok")

    app = Starlette(
        routes=[
            Route("/health", health),
            *api.routes,
            WebSocketRoute("/ws/gui", gui_socket),
            WebSocketRoute("/ws/host", host_socket),
            Route("/connect", provider.page, methods=["GET", "POST"]),
            *mcp_app.routes,
            *([Mount("/", GuiFiles(directory=GUI, html=True))] if GUI.is_dir() else []),
        ],
        middleware=[Middleware(SmallBodies), *mcp_app.user_middleware],  # the second part reads the bearer token for /mcp
        lifespan=life,
    )
    app.state.hub, app.state.owner, app.state.provider, app.state.same_site = hub, owner, provider, same_site
    logging.getLogger("skydive").info("Ready at %s", config.public_url)
    return app
