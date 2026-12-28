"""Just enough TCP/IP and HTTPS to load web pages through a tunnel; see tunnel.py."""

from __future__ import annotations

import asyncio
import ipaddress
import os
import random
import ssl
import struct
import time
import zlib
from collections import deque
from collections.abc import Callable
from functools import lru_cache
from typing import TYPE_CHECKING

import certifi

if TYPE_CHECKING:
    from .tunnel import Tunnel

_MSS = 1340
_WINDOW_SHIFT = 7
_WINDOW = 4 << 20


class TunnelError(Exception):
    """The server could not be used."""


class Refused(TunnelError):
    """The server answered but did not let us in."""


def checksum(data: bytes) -> int:
    if len(data) % 2:
        data += b"\0"
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    total = (total >> 16) + (total & 0xFFFF)
    total += total >> 16
    return ~total & 0xFFFF


# -- just enough TCP/IP -----------------------------------------------------


class Flow:
    def __init__(self, tunnel: Tunnel, kind: int):
        self.tunnel, self.kind = tunnel, kind
        self.port = random.randint(20000, 60000)
        while (kind, self.port) in tunnel._flows:
            self.port += 1
        self.event = asyncio.Event()
        tunnel._flows[kind, self.port] = self

    def flush(self) -> None:
        """Called after a batch of packets has been handled."""

    def tick(self, now: float) -> None:
        """Called a few times per second."""

    def receive(self, source: bytes, segment: bytes) -> None:
        raise NotImplementedError

    def close(self) -> None:
        self.tunnel._flows.pop((self.kind, self.port), None)

    async def changed(self) -> None:
        self.event.clear()
        if not self.tunnel._error:
            await self.event.wait()
        if self.tunnel._error:
            raise self.tunnel._error


class Lookup(Flow):
    """One DNS question, sent to several resolvers at once."""

    def __init__(self, tunnel: Tunnel, name: str):
        super().__init__(tunnel, 17)
        self.answer = ""
        self.asked = 0.0
        labels = b"".join(bytes([len(part)]) + part.encode() for part in name.split("."))
        self.question = os.urandom(2) + b"\1\0\0\1\0\0\0\0\0\0" + labels + b"\0\0\1\0\1"

    async def run(self) -> str:
        self.tick(time.monotonic())
        while not self.answer:
            await self.changed()
        return self.answer

    def tick(self, now: float) -> None:
        if not self.answer and now - self.asked > 1:
            self.asked = now
            header = struct.pack("!HHHH", self.port, 53, 8 + len(self.question), 0)
            for resolver in self.tunnel._resolvers[:3]:
                self.tunnel._send_ip(17, ipaddress.IPv4Address(resolver).packed, header + self.question, 6)

    def receive(self, source: bytes, segment: bytes) -> None:
        message = segment[8:]
        if message[:2] != self.question[:2] or len(message) < 12:
            return
        at = len(self.question)
        for _ in range(int.from_bytes(message[6:8], "big")):
            while at < len(message) and 0 < message[at] < 192:
                at += message[at] + 1
            at += 2 if at < len(message) and message[at] >= 192 else 1
            if len(message) < at + 10:
                return
            kind = int.from_bytes(message[at : at + 2], "big")
            size = int.from_bytes(message[at + 8 : at + 10], "big")
            at += 10
            if kind == 1 and size == 4 and len(message) >= at + 4:
                address = ipaddress.IPv4Address(message[at : at + 4])
                if address.is_global:
                    self.answer = str(address)
                    self.event.set()
                    return
            at += size


class Stream(Flow):
    """One TCP connection: small uploads, and downloads of any size."""

    def __init__(self, tunnel: Tunnel, target: bytes, port: int):
        super().__init__(tunnel, 6)
        self.target, self.remote_port = target, port
        self.sequence = random.getrandbits(32)
        self.expected = 0
        self.open = self.ended = self.reset = self.ack_due = False
        self.chunks: deque[bytes] = deque()
        self.early: dict[int, tuple[bytes, int]] = {}
        self.gaps: list[tuple[int, int]] = []  # Ranges in "early", newest first.
        self.selective = False  # Whether the website understands such reports.
        self.pending: deque[list] = deque()  # [end, flags, sequence, data, sent, tries]

    async def connect(self) -> None:
        self._queue(2, b"")
        while not self.open:
            if self.reset:
                raise TunnelError("The website refused the connection.")
            await self.changed()

    def _queue(self, flags: int, data: bytes) -> None:
        start = self.sequence
        self.sequence = start + len(data) + (flags & 2 != 0) & 0xFFFFFFFF
        self.pending.append([self.sequence, flags, start, data, time.monotonic(), 0])
        self._segment(flags, start, data)

    def _segment(self, flags: int, sequence: int, data: bytes = b"") -> None:
        options, window = b"", _WINDOW >> _WINDOW_SHIFT
        if flags & 2:
            # Segment size, window scale, selective acknowledgement, and padding.
            options = struct.pack("!BBHBBBBBBBB", 2, 4, _MSS, 3, 3, _WINDOW_SHIFT, 1, 1, 1, 4, 2)
            window = 65535
        elif self.gaps and self.selective:
            # Say what did arrive after a gap, so only the missing part is repeated.
            blocks = self.gaps[:3]
            options = struct.pack("!BBBB", 1, 1, 5, 2 + 8 * len(blocks)) + b"".join(
                struct.pack("!II", *block) for block in blocks
            )
        self.tunnel._send_ip(
            6,
            self.target,
            struct.pack(
                "!HHIIBBHHH",
                self.port,
                self.remote_port,
                sequence,
                self.expected,
                (20 + len(options)) // 4 << 4,
                flags,
                window,
                0,
                0,
            )
            + options
            + data,
            16,
        )

    def send(self, data: bytes) -> None:
        for at in range(0, len(data), _MSS):
            self._queue(0x18, data[at : at + _MSS])

    async def read(self) -> bytes:
        """The next data, or nothing at the end."""
        while not self.chunks:
            if self.ended or self.reset:
                return b""
            await self.changed()
        data = b"".join(self.chunks)
        self.chunks.clear()
        return data

    def tick(self, now: float) -> None:
        if self.pending:
            item = self.pending[0]
            if now - item[4] > min(4, 1 << item[5]):
                item[4], item[5] = now, item[5] + 1
                self._segment(item[1], item[2], item[3])

    def flush(self) -> None:
        if self.ack_due:
            self.ack_due = False
            self._segment(0x10, self.sequence)

    def receive(self, source: bytes, segment: bytes) -> None:
        if source != self.target or len(segment) < 20:
            return
        remote_port, _, sequence, ack, offset, flags = struct.unpack("!HHIIBB", segment[:14])
        if remote_port != self.remote_port:
            return
        if flags & 4:
            self.reset = True
            self.event.set()
            return
        if flags & 2:
            if flags & 16 and ack == self.sequence and not self.open:
                self.expected = sequence + 1 & 0xFFFFFFFF
                self.selective = _allows_selective(segment[20 : (offset >> 4) * 4])
                self.open = True
                self.pending.clear()
                self.event.set()
            self.ack_due = self.open
            return
        if not self.open:
            return
        if flags & 16:
            while self.pending and (ack - self.pending[0][0] & 0xFFFFFFFF) < 1 << 31:
                self.pending.popleft()
        data = segment[(offset >> 4) * 4 :]
        if not data and not flags & 1:
            return
        skip = self.expected - sequence & 0xFFFFFFFF
        if skip >= 1 << 31:  # Something before this is missing.
            if len(self.early) < 4096:
                self.early[sequence] = data, flags
                self._note_gap(sequence, sequence + len(data) & 0xFFFFFFFF)
            # Repeated acknowledgements tell the sender so.
            self._segment(0x10, self.sequence)
            return
        self.ack_due = True
        if not self._accept(data, flags, skip):
            return
        while self.early:
            found = (
                self.expected
                if self.expected in self.early
                else next((s for s in self.early if (self.expected - s & 0xFFFFFFFF) < 1 << 31), None)
            )
            if found is None:
                break
            self._accept(*self.early.pop(found), self.expected - found & 0xFFFFFFFF)
        self.gaps = [gap for gap in self.gaps if 0 < gap[1] - self.expected & 0xFFFFFFFF < 1 << 31]
        self.event.set()

    def _note_gap(self, start: int, end: int) -> None:
        others = []
        for low, high in self.gaps:
            # Distances from "expected" compare correctly even when numbers wrap.
            if (low - self.expected & 0xFFFFFFFF) <= (end - self.expected & 0xFFFFFFFF) and (
                start - self.expected & 0xFFFFFFFF
            ) <= (high - self.expected & 0xFFFFFFFF):
                if low - self.expected & 0xFFFFFFFF < start - self.expected & 0xFFFFFFFF:
                    start = low
                if high - self.expected & 0xFFFFFFFF > end - self.expected & 0xFFFFFFFF:
                    end = high
            else:
                others.append((low, high))
        self.gaps = [(start, end), *others]

    def _accept(self, data: bytes, flags: int, skip: int) -> bool:
        if skip > len(data) or self.ended:
            return False
        if skip < len(data):
            self.chunks.append(data[skip:])
            self.expected = self.expected + len(data) - skip & 0xFFFFFFFF
        if flags & 1:
            self.ended = True
            self.expected = self.expected + 1 & 0xFFFFFFFF
        return True

    def close(self) -> None:
        if self.open and not self.reset and not self.tunnel._error:
            self._segment(0x14, self.sequence)
        super().close()


def _allows_selective(options: bytes) -> bool:
    at = 0
    while at < len(options) and options[at]:
        if options[at] == 4:
            return True
        at += 1 if options[at] == 1 else max(2, options[at + 1] if at + 1 < len(options) else 2)
    return False


# -- web pages --------------------------------------------------------------


@lru_cache(maxsize=1)
def web_tls() -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(certifi.where())
    return context


class Response:
    def __init__(self, status: int, headers: dict[str, str], body: bytes):
        self.status, self.headers, self.body = status, headers, body

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


class WebConnection:
    """HTTPS over a tunnel. The website's certificate is fully checked."""

    def __init__(self, stream: Stream, host: str):
        self._stream, self.host = stream, host
        self._in, self._out = ssl.MemoryBIO(), ssl.MemoryBIO()
        self._tls = web_tls().wrap_bio(self._in, self._out, server_hostname=host)
        self.reusable = True

    def close(self) -> None:
        self._stream.close()

    async def _feed(self) -> bool:
        data = await self._stream.read()
        self._in.write(data)
        return bool(data)

    async def handshake(self) -> None:
        while True:
            try:
                self._tls.do_handshake()
                self._stream.send(self._out.read())
                return
            except ssl.SSLWantReadError:
                self._stream.send(self._out.read())
                if not await self._feed():
                    raise TunnelError("The website closed the connection.") from None
            except ssl.SSLError as error:
                # Someone on the way may be pretending to be the website.
                raise TunnelError("The website's identity could not be confirmed.") from error

    async def _read(self) -> bytes:
        """More of the answer, or nothing at the end."""
        while True:
            parts = []
            try:
                while data := self._tls.read(65536):
                    parts.append(data)
                if not parts:
                    return b""
            except ssl.SSLWantReadError:
                pass
            except ssl.SSLError as error:
                raise TunnelError("The website ended the connection.") from error
            if parts:
                return b"".join(parts)
            if not await self._feed():
                return b""

    async def get(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        enough: Callable[[bytearray], object] | None = None,
        data: bytes | None = None,
    ) -> Response:
        """Fetch a page, or send ``data`` if there is any.

        Reading stops early once ``enough(body)`` is true.
        """
        lines = {"Host": self.host, "Accept": "*/*", "Accept-Encoding": "gzip", **(headers or {})}
        if data is not None:
            lines["Content-Length"] = str(len(data))
        self._tls.write(
            (
                f"{'GET' if data is None else 'POST'} {path} HTTP/1.1\r\n"
                + "".join(f"{name}: {value}\r\n" for name, value in lines.items())
                + "\r\n"
            ).encode()
            + (data or b"")
        )
        self._stream.send(self._out.read())
        self.reusable = False  # Until the whole answer has been read.
        raw = bytearray()
        while (end := raw.find(b"\r\n\r\n")) < 0:
            more = await self._read()
            if not more or len(raw) > 200_000:
                raise TunnelError("The website sent no answer.")
            raw += more
        first, *others = raw[:end].decode("latin-1").split("\r\n")
        del raw[: end + 4]
        try:
            status = int(first.split()[1])
        except (IndexError, ValueError):
            raise TunnelError("The website's answer made no sense.") from None
        fields = {
            name.strip().lower(): value.strip() for name, _, value in (line.partition(":") for line in others)
        }
        chunked = "chunked" in fields.get("transfer-encoding", "").lower()
        length = fields.get("content-length", "")
        left = int(length) if length.isdigit() and not chunked else None
        if status in (204, 304):
            left = 0
        unzip = zlib.decompressobj(31) if fields.get("content-encoding") == "gzip" else None
        body = bytearray()
        while True:
            done = False
            if chunked:
                piece, done = _take_chunks(raw)
            else:
                piece = bytes(raw if left is None else raw[:left])
                raw.clear()
                if left is not None:
                    left -= len(piece)
                    done = left <= 0
            if piece:
                try:
                    body += unzip.decompress(piece) if unzip else piece
                except zlib.error:
                    raise TunnelError("The website's answer was damaged.") from None
            if done:
                self.reusable = fields.get("connection", "").lower() != "close"
                break
            if (piece and enough and enough(body)) or len(body) > 20_000_000:
                break
            more = await self._read()
            if not more:
                if chunked or left:
                    raise TunnelError("The website's answer was cut short.")
                break
            raw += more
        return Response(status, fields, bytes(body))


def _take_chunks(raw: bytearray) -> tuple[bytes, bool]:
    """Remove the complete HTTP chunks from ``raw``; True after the last one."""
    pieces = []
    while (end := raw.find(b"\r\n")) >= 0:
        try:
            size = int(raw[:end].split(b";")[0], 16)
        except ValueError:
            raise TunnelError("The website's answer was damaged.") from None
        if len(raw) < end + size + 4:
            break
        pieces.append(bytes(raw[end + 2 : end + 2 + size]))
        del raw[: end + size + 4]
        if size == 0:
            return b"".join(pieces), True
    return b"".join(pieces), False
