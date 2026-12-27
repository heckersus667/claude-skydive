"""A tiny proxy between the cloud browser and the internet.

Chromium sends every request through it: pages, redirects, scripts and WebSockets. The proxy looks the
name up once, refuses private addresses, and connects to the very address it checked. A page can not
get around it by redirecting or by changing its DNS answer in between.
"""
from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import socket
from urllib.parse import urlsplit

_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def is_private(address: str) -> bool:
    """True for everything that is not a normal public internet address."""
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address):
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if inner is None and ip in _NAT64:
            inner = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if inner is not None:
            return is_private(str(inner))
    return not ip.is_global or ip.is_multicast


class Blocked(Exception):
    pass


async def resolve(host: str, port: int) -> list[tuple]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not infos or any(is_private(info[4][0]) for info in infos):
        raise Blocked(host)
    return infos


class GuardProxy:
    """allow: exact host:port pairs that skip the check (only used by tests). block: names that are never opened."""

    def __init__(self, allow: frozenset[str] = frozenset(), block: frozenset[str] = frozenset()):
        self.allow = allow
        self.block = frozenset(name.lower() for name in block)
        self.server: asyncio.Server | None = None
        self.refused: list[str] = []

    @property
    def url(self) -> str:
        assert self.server
        return "http://127.0.0.1:%d" % self.server.sockets[0].getsockname()[1]

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._client, "127.0.0.1", 0, limit=128 * 1024)

    async def close(self) -> None:
        if self.server:
            self.server.close()
            self.server = None

    async def check(self, url: str) -> None:
        """Raise Blocked when a URL points to a place the browser may not go."""
        parts = urlsplit(url)
        await self._addresses(parts.hostname or "", parts.port or (443 if parts.scheme == "https" else 80))

    async def _addresses(self, host: str, port: int) -> list[tuple] | None:
        host = host.strip("[]").rstrip(".").lower()
        if f"{host}:{port}" in self.allow:
            return None
        if not host or host in self.block or host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            raise Blocked(host)
        return await resolve(host, port)

    async def _connect(self, host: str, port: int):
        infos = await self._addresses(host, port)
        if infos is None:
            return await asyncio.wait_for(asyncio.open_connection(host.strip("[]"), port), 15)
        error: Exception = OSError("no address")
        for family, _, _, _, address in infos[:4]:
            try:
                return await asyncio.wait_for(asyncio.open_connection(address[0], port, family=family), 8)
            except (OSError, asyncio.TimeoutError) as failed:
                error = failed
        raise error

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 30)
            line, _, rest = head.partition(b"\r\n")
            method, target, _ = line.decode("latin-1").split(" ", 2)
            if method == "CONNECT":
                host, _, port = target.rpartition(":")
                await self._tunnel(reader, writer, host, int(port), b"")
            else:
                parts = urlsplit(target)
                path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
                # One request per connection keeps this simple: every new request is checked again.
                headers = [h for h in rest.split(b"\r\n") if h and not h.lower().startswith((b"proxy-", b"connection:"))]
                upgrade = any(h.lower().startswith(b"upgrade:") for h in headers)
                headers.append(b"Connection: Upgrade" if upgrade else b"Connection: close")
                first = f"{method} {path} HTTP/1.1\r\n".encode("latin-1") + b"\r\n".join(headers) + b"\r\n\r\n"
                await self._tunnel(reader, writer, parts.hostname or "", parts.port or 80, first)
        except Blocked as blocked:
            self.refused = [*self.refused[-19:], str(blocked)]
            await self._refuse(writer, b"403 Forbidden", b"Skydive does not open private addresses.")
        except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            await self._refuse(writer, b"502 Bad Gateway", b"The site did not answer.")
        finally:
            writer.close()

    @staticmethod
    async def _refuse(writer: asyncio.StreamWriter, status: bytes, text: bytes) -> None:
        with contextlib.suppress(OSError):
            writer.write(b"HTTP/1.1 " + status + b"\r\nContent-Type: text/plain\r\nConnection: close\r\nContent-Length: %d\r\n\r\n" % len(text) + text)
            await writer.drain()

    async def _tunnel(self, reader, writer, host: str, port: int, first: bytes) -> None:
        up_reader, up_writer = await self._connect(host, port)
        try:
            if first:
                up_writer.write(first)
            else:
                writer.write(b"HTTP/1.1 200 OK\r\n\r\n")
            await asyncio.gather(_copy(reader, up_writer), _copy(up_reader, writer))
        finally:
            up_writer.close()


async def _copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except OSError:
        pass
    finally:
        with contextlib.suppress(OSError, RuntimeError):
            if writer.can_write_eof():
                writer.write_eof()
