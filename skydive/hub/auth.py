"""The owner: one password (kept only as a slow hash), a session cookie, and a brake on guessing."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque

from starlette.requests import HTTPConnection
from starlette.responses import Response

from .config import Config
from .store import Store, hashed

COOKIE = "sd_session"
SESSION_SECONDS = 30 * 24 * 3600


class Brake:
    """Allows `limit` failures per visitor and `total` for everybody inside `window` seconds."""

    def __init__(self, limit: int = 5, total: int = 60, window: float = 300):
        self.limit, self.total, self.window = limit, total, window
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _recent(self, key: str) -> int:
        times = self._failures[key]
        while times and times[0] < time.monotonic() - self.window:
            times.popleft()
        if not times:
            del self._failures[key]
        return len(times)

    def blocked(self, visitor: str) -> bool:
        return self._recent("v:" + visitor) >= self.limit or self._recent("all") >= self.total

    def failed(self, visitor: str) -> None:
        if len(self._failures) > 5000:
            self._failures.clear()
        for key in ("v:" + visitor, "all"):
            self._failures[key].append(time.monotonic())

    def passed(self, visitor: str) -> None:
        self._failures.pop("v:" + visitor, None)
        if self._failures["all"]:
            self._failures["all"].pop()


class Owner:
    def __init__(self, config: Config, store: Store):
        self._config, self._store = config, store
        known = store["settings"].get("password") or {}
        self._salt = bytes.fromhex(known.get("salt", "")) or secrets.token_bytes(16)
        self._digest = self._hash(config.password)
        if known.get("check") != self._digest.hex():
            # A new password ends all logins and cuts Claude off.
            for section in ("sessions", "access", "refresh"):
                store[section].clear()
            store["settings"]["password"] = {"salt": self._salt.hex(), "check": self._digest.hex()}
            store.save()
        self.brake = Brake()
        self.code_brake = Brake(limit=8, total=100)  # for pairing codes

    def _hash(self, password: str) -> bytes:
        return hashlib.scrypt(password.encode(), salt=self._salt, n=2**14, r=8, p=1)

    def visitor(self, request: HTTPConnection) -> str:
        if self._config.trust_proxy:
            # The last entry was written by the proxy in front of us; earlier ones can be made up.
            forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
            if forwarded:
                return forwarded[:64]
        return request.client.host if request.client else "unknown"

    async def password_ok(self, request: HTTPConnection, password: str) -> bool | None:
        """True or False, or None when there were too many wrong tries."""
        visitor = self.visitor(request)
        if self.brake.blocked(visitor):
            return None
        self.brake.failed(visitor)  # counted before the slow check, so many tries at once do not slip through
        good = len(password) <= 1000 and hmac.compare_digest(await asyncio.to_thread(self._hash, password), self._digest)
        if good:
            self.brake.passed(visitor)
        return good

    def log_in(self, request: HTTPConnection, response: Response) -> None:
        token = secrets.token_urlsafe(32)
        self._store["sessions"][hashed(token)] = {"expires": time.time() + SESSION_SECONDS}
        self._store.save()
        https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").split(",")[0].strip() == "https"
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, secure=https, samesite="strict", path="/")

    def log_out(self, request: HTTPConnection, response: Response) -> None:
        self._store["sessions"].pop(hashed(request.cookies.get(COOKIE, "")), None)
        self._store.save()
        response.delete_cookie(COOKIE, path="/")

    def known(self, connection: HTTPConnection) -> bool:
        session = self._store["sessions"].get(hashed(connection.cookies.get(COOKIE, "")))
        return bool(session and session["expires"] > time.time())
