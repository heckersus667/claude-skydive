"""HTTP and WebSocket side of the pretend hub. Same addresses and answers as the real one."""
from __future__ import annotations

import json
import mimetypes
import queue
import secrets
import struct
import threading
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .state import Demo, Refused
from .ws import Closed, Socket, accept_key

MAX_BODY = 64 * 1024
TYPES = {".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".html": "text/html"}


class Page:
    """One open page. A queue keeps slow phones from blocking the hub."""

    def __init__(self, socket: Socket):
        self.socket = socket
        self.watching: str | None = None
        self.outbox: queue.Queue = queue.Queue(maxsize=200)

    def push(self, message) -> None:
        try:
            self.outbox.put_nowait(message)
        except queue.Full:
            self.socket.close(1013)   # the page connects again and gets the newest state

    def pump(self) -> None:
        try:
            while (message := self.outbox.get()) is not None:
                self.socket.send(message)
        except Closed:
            pass


class DemoHub(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, gui: Path, *, port: int = 0, host: str = "127.0.0.1", password: str = "demo", demo: Demo | None = None):
        super().__init__((host, port), Handler)
        self.gui = gui.resolve()
        self.password = password
        self.demo = demo or Demo()
        self.sessions: set[str] = set()
        self.door = secrets.token_urlsafe(18)    # one-time login link for the launcher
        self.pages: set[Page] = set()
        self.pages_lock = threading.Lock()
        self.demo.tell = self.tell
        self.demo.show = self.show

    @property
    def url(self) -> str:
        return f"http://{self.server_address[0]}:{self.server_port}"

    def tell(self, message: dict) -> None:
        text = json.dumps(message)
        for page in self.open_pages():
            page.push(text)

    def show(self, screen: str) -> None:
        for page in self.open_pages():
            if page.watching == screen:
                self.send_frame(page)

    def send_frame(self, page: Page) -> None:
        shot = self.demo.frame(page.watching or "")
        if shot:
            head = json.dumps(shot[0]).encode()
            page.push(struct.pack(">I", len(head)) + head + shot[1])

    def open_pages(self) -> list[Page]:
        with self.pages_lock:
            return list(self.pages)

    def drop_pages(self) -> None:
        """Cuts every live line, like an iPhone does with an app in the background."""
        for page in self.open_pages():
            page.socket.close(1001)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: DemoHub

    def log_message(self, *args) -> None:
        pass

    # ---- entry points ----
    def do_GET(self) -> None:
        path = unquote(urlsplit(self.path).path)
        if path == "/ws/gui":
            self.live()
        elif path.startswith("/api/"):
            self.answer("GET", path)
        elif path.startswith("/open/"):
            self.open_door(path[6:])
        else:
            self.file(path)

    def do_POST(self) -> None:
        self.answer("POST", unquote(urlsplit(self.path).path))

    def do_DELETE(self) -> None:
        self.answer("DELETE", unquote(urlsplit(self.path).path))

    # ---- login ----
    def session(self) -> str | None:
        cookie = SimpleCookie(self.headers.get("Cookie", "")).get("sd_session")
        return cookie.value if cookie and cookie.value in self.server.sessions else None

    def same_origin(self) -> bool:
        origin = self.headers.get("Origin")
        return origin is None or urlsplit(origin).netloc == self.headers.get("Host")

    def new_session(self) -> str:
        token = secrets.token_urlsafe(24)
        self.server.sessions.add(token)
        return f"sd_session={token}; Path=/; HttpOnly; SameSite=Strict"

    def open_door(self, key: str) -> None:
        ok = secrets.compare_digest(key.encode(), self.server.door.encode())
        self.send(302, b"", "text/plain", {"Location": "/", **({"Set-Cookie": self.new_session()} if ok else {})})

    # ---- the API ----
    def answer(self, method: str, path: str) -> None:
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if size > MAX_BODY:
                self.close_connection = True
                raise Refused(413, "That is too long.")
            body = json.loads(self.rfile.read(size) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
            if method != "GET" and not self.same_origin():
                raise Refused(403, "Wrong origin.")
            if (method, path) == ("POST", "/api/login"):
                if not secrets.compare_digest(str(body.get("password", "")).encode(), self.server.password.encode()):
                    raise Refused(401, "Wrong password.")
                return self.json({"ok": True}, headers={"Set-Cookie": self.new_session()})
            if not self.session():
                raise Refused(401, "Please log in.")
            self.json(self.route(method, path, body))
        except Refused as error:
            self.json({"error": str(error)}, error.status)
        except (ValueError, KeyError, TypeError):
            self.json({"error": "That request is not valid."}, 400)

    def route(self, method: str, path: str, body: dict) -> dict:
        demo = self.server.demo
        ok = {"ok": True}
        match (method, path.strip("/").split("/")[1:]):
            case "GET", ["state"]:
                return demo.state()
            case "GET", ["connector"]:
                return {"url": f"{self.server.url}/mcp"}
        demo.calls.append((method, path, body))
        match (method, path.strip("/").split("/")[1:]):
            case "POST", ["logout"]:
                self.server.sessions.discard(self.session())
            case "POST", ["settings"]:
                demo.set_mode(body["mode"])
            case "POST", ["stop"]:
                demo.stop(body.get("screen"))
            case "POST", ["resume"]:
                demo.resume(body.get("screen"))
            case "POST", ["approvals", approval]:
                demo.answer(approval, body["allow"] is True)
                return {"ok": True, "state": "allowed" if body["allow"] else "denied", "done": bool(body["allow"]), "note": ""}
            case "POST", ["screens"]:
                if body["kind"] != "browser":
                    raise Refused(400, "Only a browser can be added here.")
                made = demo.add_screen("browser", body["name"])
                demo.event(made["id"], "you", f"Added {made['name']}")
                return {"id": made["id"]}
            case "DELETE", ["screens", screen]:
                demo.remove_screen(screen)
            case "POST", ["pair"]:
                return demo.pair(body["kind"], body["name"], self.server.url)
            case "POST", ["claude", "disconnect"]:
                demo.cut_off_claude()
            case "POST", ["act"]:
                demo.act(body["screen"], body["action"])
            case "POST", ["fly"]:
                return demo.fly(body["screen"], [str(step) for step in body["steps"]])
            case _:
                raise Refused(404, "Unknown address.")
        return ok

    # ---- live line ----
    def live(self) -> None:
        key = self.headers.get("Sec-WebSocket-Key")
        if not key or not self.same_origin():
            return self.json({"error": "Not a live line."}, 400)
        if not self.session():
            return self.json({"error": "Please log in."}, 401)
        self.send_response(101)
        for name, value in (("Upgrade", "websocket"), ("Connection", "Upgrade"), ("Sec-WebSocket-Accept", accept_key(key))):
            self.send_header(name, value)
        self.end_headers()
        self.close_connection = True
        hub, page = self.server, Page(Socket(self.rfile, self.connection))
        threading.Thread(target=page.pump, daemon=True).start()
        page.push(json.dumps({"type": "state", "state": hub.demo.state()}))
        for event in hub.demo.events:
            page.push(json.dumps({"type": "event", "event": event}))
        with hub.pages_lock:
            hub.pages.add(page)
        try:
            while True:
                message = json.loads(page.socket.receive())
                if message.get("type") == "watch":
                    page.watching = message.get("screen")
                    hub.send_frame(page)
                    hub.demo.start_story()
        except (Closed, ValueError):
            pass
        finally:
            with hub.pages_lock:
                hub.pages.discard(page)
            page.push(None)

    # ---- files and answers ----
    def file(self, path: str) -> None:
        target = (self.server.gui / path.lstrip("/")).resolve()
        if path == "/":
            target = self.server.gui / "index.html"
        if not target.is_relative_to(self.server.gui) or not target.is_file():
            return self.json({"error": "Not found."}, 404)
        kind = TYPES.get(target.suffix) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send(200, target.read_bytes(), kind, {"Cache-Control": "no-cache"})

    def json(self, data: dict, status: int = 200, headers: dict | None = None) -> None:
        self.send(status, json.dumps(data).encode(), "application/json", {"Cache-Control": "no-store", **(headers or {})})

    def send(self, status: int, body: bytes, kind: str, headers: dict) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)
