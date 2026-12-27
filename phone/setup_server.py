"""The installer page for a-Shell mini. It runs only on this phone and only while it is open. Standard library only.

The page can: show what was downloaded, put it in place, get a newer version, save and check the hub address,
start the demo, list the installed files and delete everything again.
"""
from __future__ import annotations

import json
import mimetypes
import queue
import secrets
import shutil
import sys
import threading
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

import install
import launcher

HERE = Path(__file__).resolve().parent
PAGE = "default-src 'none'; img-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
MAX_BODY = 4096


class Refused(Exception):
    pass


def home() -> Path:
    return install.documents() / "claude-skydive"


def installed() -> dict | None:
    if not (home() / "phone" / "launcher.py").is_file():
        return None
    try:
        version = json.loads((home() / "version.json").read_text("utf-8"))
        return version if isinstance(version, dict) else {}
    except (OSError, ValueError):
        return {}      # installed by an older installer


class Setup(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, ready: dict | None = None, *, port: int = 0, source: str = install.URL):
        super().__init__(("127.0.0.1", port), Handler)
        self.key = secrets.token_urlsafe(18)     # only the page that a-Shell opened knows it
        self.source = source
        self.ready = ready                       # a checked download that waits for Install
        self.job = {"state": "idle", "bytes": 0, "error": ""}
        self.lock = threading.Lock()
        self.todo: queue.Queue = queue.Queue()   # addresses for the main thread to open. None ends the page
        self.demo = None
        # Kept in memory, because installing and deleting move these files away.
        self.files = {f"/{file.name}": file.read_bytes() for file in (HERE / "setup").iterdir() if file.is_file()}

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}/open/{self.key}"

    # ---- what the page can do ----
    def state(self) -> dict:
        return {"ready": self.ready, "installed": installed(), "job": dict(self.job), "hub": launcher.load().get("hub"),
                "source": f"github.com/{install.REPO}", "branch": install.BRANCH, "folder": "Documents/claude-skydive"}

    def download(self) -> None:
        with self.lock:
            if self.job["state"] == "loading":
                raise Refused("busy")
            self.job = {"state": "loading", "bytes": 0, "error": ""}
        threading.Thread(target=self._download, daemon=True).start()

    def _download(self) -> None:
        try:
            data = bytearray()
            with urllib.request.urlopen(self.source, timeout=60) as answer:
                while part := answer.read(65536):
                    data += part
                    self.job["bytes"] = len(data)
                    if len(data) > install.MAX_BYTES:
                        raise ValueError("The download is too big.")
            with self.lock:
                self.ready = None                # its folder is about to be replaced
                self.ready = install.stage(bytes(data))
                self.job["state"] = "done"
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            self.job.update(state="failed", error=str(error)[:200])

    def install(self) -> None:
        with self.lock:
            if not self.ready:
                raise Refused("nothing")
            install.finish(self.ready)
            self.ready = None

    def remove(self) -> None:
        with self.lock:
            if self.job["state"] == "loading":
                raise Refused("busy")
            self.stop_demo()
            launcher.delete_files()
            self.ready = None

    def start_demo(self) -> str:
        with self.lock:
            if installed() is None:
                raise Refused("nothing")
            self.stop_demo()
            sys.path.insert(0, str(home() / "phone"))
            from demo.hub import DemoHub
            from demo.state import Demo
            self.demo = DemoHub(home() / "gui", demo=Demo(story=True))
            threading.Thread(target=self.demo.serve_forever, daemon=True).start()
            return f"{self.demo.url}/open/{self.demo.door}"

    def stop_demo(self) -> None:
        if self.demo:
            self.demo.shutdown()
            self.demo.server_close()
            self.demo = None

    def set_hub(self, text: str) -> dict:
        url = launcher.clean_url(text)
        if not url:
            raise Refused("address")
        launcher.save({**launcher.load(), "hub": url})
        safe = url.startswith("https://") or launcher.LOCAL.fullmatch(urlsplit(url).hostname or "")
        return {"hub": url, "plain": not safe}

    def list_files(self) -> list[dict]:
        root = home()
        return [{"path": file.relative_to(root).as_posix(), "bytes": file.stat().st_size} for file in sorted(root.rglob("*"))
                if file.is_file() and "new" not in file.relative_to(root).parts[:1] and "__pycache__" not in file.parts]

    def do(self, what: str, body: dict) -> dict:
        match what:
            case "download":
                self.download()
            case "install":
                self.install()
            case "remove":
                self.remove()
            case "hub":
                return self.set_hub(str(body.get("url", "")))
            case "check":
                result, why = launcher.check(launcher.load().get("hub") or "")
                return {"result": result, "why": why}
            case "open-hub":
                url = launcher.load().get("hub")
                if not url:
                    raise Refused("address")
                self.todo.put(url)
            case "demo":
                return {"url": self.start_demo()}
            case "close":
                self.todo.put(None)
            case _:
                raise Refused("unknown")
        return {"ok": True}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: Setup

    def log_message(self, *args) -> None:
        pass

    def known(self, key: str) -> bool:
        """Other apps and websites can reach this address too. They do not know the key."""
        return (self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"
                and secrets.compare_digest(key.encode(), self.server.key.encode()))

    def do_GET(self) -> None:
        path = unquote(urlsplit(self.path).path)
        if path.startswith("/open/") and self.known(path[6:]):
            self.send(200, self.server.files["/index.html"], "text/html")
        elif path in ("/setup.css", "/setup.js", "/icon.svg"):
            self.send(200, self.server.files[path], mimetypes.guess_type(path)[0] or "text/plain")
        elif path in ("/api/state", "/api/files") and self.known(self.headers.get("X-Setup-Key", "")):
            self.json(self.server.state() if path == "/api/state" else {"files": self.server.list_files()})
        else:
            self.json({"error": "unknown"}, 404)

    def do_POST(self) -> None:
        size = self.headers.get("Content-Length", "0")
        if not size.isdigit() or int(size) > MAX_BODY:
            self.close_connection = True
            return self.json({"error": "unknown"}, 413)
        raw = self.rfile.read(int(size))
        path = urlsplit(self.path).path
        if not path.startswith("/api/") or not self.known(self.headers.get("X-Setup-Key", "")):
            return self.json({"error": "unknown"}, 404)
        try:
            body = json.loads(raw or b"{}")
            self.json(self.server.do(path[5:], body if isinstance(body, dict) else {}))
        except Refused as error:
            self.json({"error": str(error)}, 409)
        except (OSError, ValueError, ImportError) as error:
            self.json({"error": "failed", "why": str(error)[:200]}, 500)

    def json(self, data: dict, status: int = 200) -> None:
        self.send(status, json.dumps(data).encode(), "application/json")

    def send(self, status: int, body: bytes, kind: str) -> None:
        self.send_response(status)
        for name, value in {"Content-Type": f"{kind}; charset=utf-8", "Content-Length": str(len(body)), "Cache-Control": "no-store",
                            "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Content-Security-Policy": PAGE}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)


def main(ready: dict | None = None, *, download: bool = False, port: int = 8376) -> int:
    try:
        server = Setup(ready, port=port)
    except OSError:
        server = Setup(ready)                    # the usual port is taken
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if download:
        server.download()
    print(launcher.say("setup", url=server.url), flush=True)
    launcher.open_page(server.url, inside=True)
    try:
        while True:
            try:
                address = server.todo.get(timeout=1)     # short waits, so Ctrl-C always gets through
            except queue.Empty:
                continue
            if address is None:
                break
            launcher.open_page(address)
    except KeyboardInterrupt:
        pass
    server.stop_demo()
    server.shutdown()
    server.server_close()
    shutil.rmtree(home() / "new", ignore_errors=True)    # downloaded, but Install was not tapped
    print(launcher.say("setup_end"))
    return 0
