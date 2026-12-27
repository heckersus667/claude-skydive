"""Just enough WebSocket (RFC 6455) for one page: text and binary messages, ping and close."""
from __future__ import annotations

import base64
import hashlib
import struct
import threading

_MAGIC = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_MESSAGE = 1 << 20
TEXT, BINARY, CLOSE, PING, PONG = 1, 2, 8, 9, 10


def accept_key(key: str) -> str:
    return base64.b64encode(hashlib.sha1(key.encode() + _MAGIC).digest()).decode()


class Closed(Exception):
    pass


class Socket:
    def __init__(self, reader, connection):
        self._in = reader
        self._out = connection
        self._lock = threading.Lock()

    def send(self, data: str | bytes) -> None:
        if isinstance(data, str):
            self._send(TEXT, data.encode())
        else:
            self._send(BINARY, data)

    def close(self, code: int = 1000) -> None:
        try:
            self._send(CLOSE, struct.pack(">H", code))
        except Closed:
            pass

    def _send(self, kind: int, body: bytes) -> None:
        size = len(body)
        if size < 126:
            head = struct.pack(">BB", 0x80 | kind, size)
        elif size < 65536:
            head = struct.pack(">BBH", 0x80 | kind, 126, size)
        else:
            head = struct.pack(">BBQ", 0x80 | kind, 127, size)
        with self._lock:
            try:
                self._out.sendall(head + body)
            except OSError as error:
                raise Closed from error

    def receive(self) -> str:
        """The next text message. Raises Closed when the page is gone."""
        parts = b""
        while True:
            first, second = self._read(2)
            size = second & 0x7F
            if size == 126:
                (size,) = struct.unpack(">H", self._read(2))
            elif size == 127:
                (size,) = struct.unpack(">Q", self._read(8))
            if not second & 0x80 or size + len(parts) > MAX_MESSAGE:
                raise Closed   # a browser always masks what it sends
            mask = self._read(4)
            body = bytes(b ^ mask[i % 4] for i, b in enumerate(self._read(size)))
            kind = first & 0x0F
            if kind == CLOSE:
                self.close()
                raise Closed
            if kind == PING:
                self._send(PONG, body)
            elif kind in (0, TEXT, BINARY):
                parts += body
                if first & 0x80:
                    return parts.decode("utf-8", "replace")

    def _read(self, size: int) -> bytes:
        try:
            data = self._in.read(size)
        except (OSError, ValueError) as error:
            raise Closed from error
        if len(data) < size:
            raise Closed
        return data
