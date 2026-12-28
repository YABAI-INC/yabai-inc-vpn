"""What one guest of our server sends to the internet, and what comes back.

The guest's packets end here. Each of its connections is made anew by this program, like a
browser would make it, so nothing about the computer's network has to change and no administrator
rights are needed. It also means that one place decides where guests may go; see ``may_reach``.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import random
import struct
import time
from collections import deque
from collections.abc import Callable

from ..vpn.traffic import checksum

log = logging.getLogger(__name__)

_MSS = 1340
_SHIFT = 7
_MOST_WAITING = 1 << 20  # Bytes of one connection on their way in one direction.
_MOST_TCP, _MOST_UDP = 400, 300  # Connections of one guest.
_UDP_IDLE, _TCP_IDLE, _HALF_IDLE = 60, 30 * 60, 60
_TRIES = 8
_FIN, _SYN, _RST, _PUSH, _ACK = 1, 2, 4, 8, 16
_MASK = 0xFFFFFFFF
_MAIL = 25


def may_reach(target: bytes, kind: int, port: int, own: frozenset[bytes] = frozenset()) -> bool:
    """Never the host's home network or the computer itself, and no mail servers, because that
    would be used for spam. ``own`` is the host's public address, which is its router."""
    address = ipaddress.IPv4Address(target)
    return (
        address.is_global
        and not address.is_multicast
        and target not in own
        and not (kind == 6 and port == _MAIL)
    )


class Pace:
    """Keeps all guests together below a speed, in megabits per second."""

    def __init__(self, speed: float):
        self._each = 8 / (speed * 1_000_000)
        self._free = 0.0  # When what was let through so far has had its time.

    def _count(self, size: int) -> float:
        now = time.monotonic()
        self._free = max(self._free, now - 0.05) + size * self._each
        return self._free - now

    async def wait(self, size: int) -> None:
        if (seconds := self._count(size)) > 0:
            await asyncio.sleep(seconds)

    def lets(self, size: int) -> bool:
        """For what cannot wait. Whoever sent it notices the loss and slows down."""
        if self._free - time.monotonic() > 0.3:
            return False
        self._count(size)
        return True


class _Datagrams(asyncio.DatagramProtocol):
    """One UDP conversation with the internet."""

    def __init__(self, relay: Relay, key: tuple):
        self.relay, self.key = relay, key
        self.transport = None
        self.first: list[bytes] = []
        self.used = time.monotonic()

    def connection_made(self, transport) -> None:
        self.transport = transport
        for data in self.first:
            transport.sendto(data)
        self.first.clear()

    def send(self, data: bytes) -> None:
        self.used = time.monotonic()
        if self.transport:
            self.transport.sendto(data)
        elif len(self.first) < 16:
            self.first.append(data)

    def datagram_received(self, data, _address) -> None:
        # Larger ones would have to be cut up, which hardly any service relies on.
        if len(data) > _MSS + 40 or not self.relay.pace.lets(len(data)):
            return
        self.used = time.monotonic()
        guest, port, target, target_port = self.key
        self.relay.reply(
            17, target, guest, struct.pack("!HHHH", target_port, port, 8 + len(data), 0) + data, 6
        )

    def error_received(self, error) -> None:
        self.close()

    def close(self) -> None:
        self.relay.datagrams.pop(self.key, None)
        if self.transport:
            self.transport.close()


class _Part:
    """A piece that was sent to the guest and is not confirmed yet."""

    __slots__ = ("start", "end", "flags", "data", "sent", "tries", "arrived")

    def __init__(self, start: int, flags: int, data: bytes):
        self.start, self.flags, self.data = start, flags, data
        self.end = start + len(data) + (flags & (_SYN | _FIN) != 0)
        self.sent, self.tries, self.arrived = 0.0, 0, False


class _Call:
    """One TCP connection: this end of the guest's, and our own to the internet."""

    def __init__(self, relay: Relay, key: tuple, segment: bytes):
        self.relay, self.key = relay, key
        self.used = time.monotonic()
        self.over = self.open = False
        # From the guest to the internet
        self.expected = int.from_bytes(segment[4:8], "big") + 1 & _MASK
        self.early: dict[int, tuple[bytes, bool]] = {}
        self.up: deque[bytes] = deque()  # An empty one is the end.
        self.up_size = 0
        self.up_ended = False
        self.up_event = asyncio.Event()
        self._told_window = _MOST_WAITING
        self._unconfirmed = 0
        self._timer: asyncio.TimerHandle | None = None
        # From the internet to the guest. Numbers only grow here, and are cut to 32 bits on the way.
        self.confirmed = self.next = random.getrandbits(31) + (1 << 32)
        self.waiting = bytearray()
        self.parts: deque[_Part] = deque()
        self.room = asyncio.Event()
        self.down_ended = self.end_sent = False
        self.speed, self.ceiling = 10 * _MSS, 4 << 20  # Bytes on their way: now, and before a loss.
        self.trip, self.repeats = 0.3, 0
        self.recover = 0
        self.size, self.shift, self.selective = _options(segment)
        self.window = int.from_bytes(segment[14:16], "big")
        self.tasks = [asyncio.create_task(self._run())]

    # .. our own connection .................................................

    async def _run(self) -> None:
        _, _, target, port = self.key
        writer = None
        try:
            async with asyncio.timeout(15):
                reader, writer = await asyncio.open_connection(str(ipaddress.IPv4Address(target)), port)
            self.open = True
            self._send(_Part(self.next, _SYN | _ACK, b""))
            self.tasks.append(asyncio.create_task(self._upwards(writer)))
            while data := await reader.read(65536):
                await self.relay.pace.wait(len(data))
                self.waiting += data
                self._push()
                while len(self.waiting) > _MOST_WAITING // 2:
                    self.room.clear()
                    await self.room.wait()
            self.down_ended = True
            self._push()
            while not (self.up_ended and not self.parts and not self.waiting and not self.up):
                await asyncio.sleep(0.5)  # The other direction may still go on; see tick().
            self.close()
        except (OSError, TimeoutError):
            self.close(reset=True)
        finally:
            if writer:
                writer.close()

    async def _upwards(self, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                while not self.up:
                    self.up_event.clear()
                    await self.up_event.wait()
                data = self.up[0]
                if not data:
                    writer.write_eof()
                    self.up.clear()
                    return
                await self.relay.pace.wait(len(data))
                writer.write(data)
                await writer.drain()
                self.up.popleft()
                self.up_size -= len(data)
                if self._told_window < _MOST_WAITING // 4 and self._window() > _MOST_WAITING // 2:
                    self._confirm()  # The guest had to wait, and may go on.
        except OSError:
            self.close(reset=True)

    def close(self, reset: bool = False) -> None:
        if self.over:
            return
        self.over = True
        self.relay.calls.pop(self.key, None)
        if reset:
            self._segment(_RST | _ACK, self.next)
        if self._timer:
            self._timer.cancel()
        me = asyncio.current_task()
        for task in self.tasks:
            if task is not me:
                task.cancel()

    # .. sending to the guest ...............................................

    def _window(self) -> int:
        return max(0, _MOST_WAITING - self.up_size)

    def _segment(self, flags: int, start: int, data: bytes = b"") -> None:
        options = b""
        self._told_window = window = self._window()
        window = min(65535, window if flags & _SYN else window >> (_SHIFT if self.shift >= 0 else 0))
        if flags & _SYN:
            options = struct.pack("!BBH", 2, 4, _MSS)
            if self.shift >= 0:
                options += bytes([3, 3, _SHIFT, 1])
            if self.selective:
                options += bytes([1, 1, 4, 2])
        elif self.selective and self.early:
            blocks = self._gaps()
            options = bytes([1, 1, 5, 2 + 8 * len(blocks)]) + b"".join(
                struct.pack("!II", *block) for block in blocks
            )
        guest, port, target, target_port = self.key
        self.relay.reply(
            6,
            target,
            guest,
            struct.pack(
                "!HHIIBBHHH",
                target_port,
                port,
                start & _MASK,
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
        self._unconfirmed = 0

    def _gaps(self) -> list[tuple[int, int]]:
        """What did arrive after something that is missing, so that only that is sent again."""
        found: list[list[int]] = []
        for start in sorted(self.early, key=lambda s: s - self.expected & _MASK):
            end = start + len(self.early[start][0]) & _MASK
            if found and found[-1][1] == start:
                found[-1][1] = end
            else:
                found.append([start, end])
        return [(start, end) for start, end in found[:3]]

    def _send(self, part: _Part) -> None:
        self.parts.append(part)
        self.next = part.end
        part.sent = time.monotonic()
        self._segment(part.flags, part.start, part.data)

    def _again(self, part: _Part) -> None:
        part.tries += 1
        part.sent = time.monotonic()
        self._segment(part.flags, part.start, part.data)

    def _push(self) -> None:
        """Send as much as may be on its way at once."""
        if self.over:
            return
        most = min(self.speed, self.window)
        away = self.next - self.confirmed
        while self.waiting and away < most:
            data = bytes(self.waiting[: min(self.size, _MSS)])
            del self.waiting[: len(data)]
            self._send(_Part(self.next, _ACK | _PUSH, data))
            away += len(data)
        if len(self.waiting) < _MOST_WAITING // 4:
            self.room.set()
        if self.down_ended and not self.waiting and not self.end_sent:
            self.end_sent = True
            self._send(_Part(self.next, _FIN | _ACK, b""))

    def tick(self, now: float) -> None:
        first = next((part for part in self.parts if not part.arrived), None)
        if first and now - first.sent > max(0.25, self.trip * 2.5) * 2**first.tries:
            if first.tries >= _TRIES:
                self.close(reset=True)
                return
            self.ceiling, self.speed = max(self.speed // 2, 4 * _MSS), 4 * _MSS
            self.recover = self.next
            self._again(first)
        elif not first and self.waiting and now - self.used > 1:
            self.used = now  # The guest said "wait", and its "go on" may have been lost.
            data = bytes(self.waiting[:1])
            del self.waiting[:1]
            self._send(_Part(self.next, _ACK | _PUSH, data))
        half = self.up_ended or self.down_ended
        if now - self.used > (_HALF_IDLE if half else _TCP_IDLE):
            self.close(reset=True)

    # .. receiving from the guest ...........................................

    def receive(self, segment: bytes) -> None:
        self.used = now = time.monotonic()
        sequence, ack, offset, flags, window = struct.unpack("!IIBBH", segment[4:16])
        if flags & _RST:
            self.close()
            return
        if flags & _SYN:
            if self.open and self.parts and self.parts[0].flags & _SYN:
                self._again(self.parts[0])
            return
        if not self.open:
            return
        start = (offset >> 4) * 4
        data = segment[start:]
        if flags & _ACK:
            self.window = window << max(0, self.shift)
            self._confirmed(ack, segment[20:start], bool(data), now)
        if data or flags & _FIN:
            self._arrived(sequence, data, bool(flags & _FIN))

    def _confirmed(self, ack: int, options: bytes, has_data: bool, now: float) -> None:
        moved = ack - self.confirmed & _MASK
        if moved > self.next - self.confirmed:
            return  # An old one, or nonsense.
        if moved:
            self.confirmed += moved
            self.repeats = 0
            while self.parts and self.parts[0].end <= self.confirmed:
                part = self.parts.popleft()
                if not part.tries and not part.arrived:
                    self.trip += (now - part.sent - self.trip) / 8
            if self.confirmed >= self.recover:
                self.speed = min(
                    4 << 20,
                    self.speed + (moved if self.speed < self.ceiling else max(1, _MSS * moved // self.speed)),
                )
        elif not has_data and self.parts:
            self.repeats += 1
        highest = self._note_arrived(options)
        lost = self.repeats >= 3 or highest > self.confirmed + 3 * _MSS
        if lost and self.parts:
            if self.confirmed >= self.recover:  # The first loss of this round.
                self.recover = self.next
                self.ceiling = self.speed = max(int(self.speed * 0.7), 4 * _MSS)
            sent = 0
            for number, part in enumerate(self.parts):
                if sent == 8 or (number and part.end > highest):
                    break
                if not part.arrived and now - part.sent > self.trip:
                    self._again(part)
                    sent += 1
        self._push()

    def _note_arrived(self, options: bytes) -> int:
        highest = 0
        for kind, value in _each_option(options):
            if kind != 5:
                continue
            for at in range(0, len(value) - 7, 8):
                low, high = (
                    self.confirmed + (number - self.confirmed & _MASK)
                    for number in struct.unpack("!II", value[at : at + 8])
                )
                if not low < high <= self.next:
                    continue
                highest = max(highest, high)
                for part in self.parts:
                    if part.start >= high:
                        break
                    if part.start >= low and part.end <= high:
                        part.arrived = True
        return highest

    def _arrived(self, sequence: int, data: bytes, last: bool) -> None:
        skip = self.expected - sequence & _MASK
        if skip >= 1 << 31:  # Something before this is missing.
            if len(self.early) < 1024 and (sequence - self.expected & _MASK) < _MOST_WAITING:
                self.early[sequence] = data, last
            self._confirm()
            return
        self._accept(data, last, skip)
        while self.early:
            found = next((s for s in self.early if (self.expected - s & _MASK) < 1 << 31), None)
            if found is None:
                break
            self._accept(*self.early.pop(found), self.expected - found & _MASK)
        self._unconfirmed += 1
        if self._unconfirmed >= 2 or last:
            self._confirm()
        elif not self._timer:
            self._timer = asyncio.get_running_loop().call_later(0.03, self._confirm_late)

    def _accept(self, data: bytes, last: bool, skip: int) -> None:
        if self.up_ended or skip > len(data) or self.up_size > _MOST_WAITING:
            return
        if data := data[skip:]:
            self.expected = self.expected + len(data) & _MASK
            self.up.append(data)
            self.up_size += len(data)
        if last:
            self.expected = self.expected + 1 & _MASK
            self.up_ended = True
            self.up.append(b"")
        self.up_event.set()

    def _confirm_late(self) -> None:
        self._timer = None
        if self._unconfirmed:
            self._confirm()

    def _confirm(self) -> None:
        if not self.over:
            self._segment(_ACK, self.next)


def _each_option(options: bytes):
    at = 0
    while at < len(options) and options[at]:
        if options[at] == 1:
            at += 1
            continue
        size = options[at + 1] if at + 1 < len(options) else 0
        if size < 2:
            return
        yield options[at], options[at + 2 : at + size]
        at += size


def _options(segment: bytes) -> tuple[int, int, bool]:
    """Largest segment, window scale (-1 for none) and selective acknowledgement of a guest."""
    size, shift, selective = 536, -1, False
    for kind, value in _each_option(segment[20 : (segment[12] >> 4) * 4]):
        if kind == 2 and len(value) == 2:
            size = max(200, int.from_bytes(value, "big"))
        elif kind == 3 and len(value) == 1:
            shift = min(14, value[0])
        elif kind == 4:
            selective = True
    return size, shift, selective


class Relay:
    """Everything one guest does. ``send`` takes a whole IP packet for the guest."""

    def __init__(self, send: Callable[[bytes], None], pace: Pace, allowed: Callable[[bytes, int, int], bool]):
        self._send, self.pace, self._allowed = send, pace, allowed
        self.datagrams: dict[tuple, _Datagrams] = {}
        self.calls: dict[tuple, _Call] = {}
        self._opening: set[asyncio.Task] = set()

    def receive(self, packet: bytes) -> None:
        """A packet from the guest. Its content is a stranger's, so nothing is taken for granted."""
        if len(packet) < 28 or packet[0] >> 4 != 4:
            return
        start, end = (packet[0] & 15) * 4, int.from_bytes(packet[2:4], "big")
        if (
            start < 20 or not start + 8 <= end <= len(packet) or int.from_bytes(packet[6:8], "big") & 0x3FFF
        ):  # A fragment.
            return
        kind, segment = packet[9], packet[start:end]
        port, target_port = struct.unpack("!HH", segment[:4])
        key = packet[12:16], port, packet[16:20], target_port
        if not target_port:
            return
        if kind == 17:
            self._datagram(key, segment)
        elif kind == 6 and len(segment) >= 20 and 20 <= (segment[12] >> 4) * 4 <= len(segment):
            self._call(key, segment)

    def _datagram(self, key: tuple, segment: bytes) -> None:
        flow = self.datagrams.get(key)
        if not flow:
            if len(self.datagrams) >= _MOST_UDP or not self._allowed(key[2], 17, key[3]):
                return
            flow = self.datagrams[key] = _Datagrams(self, key)
            task = asyncio.create_task(self._open(flow))
            self._opening.add(task)
            task.add_done_callback(self._opening.discard)
        if self.pace.lets(len(segment)):
            flow.send(segment[8:])

    async def _open(self, flow: _Datagrams) -> None:
        try:
            await asyncio.get_running_loop().create_datagram_endpoint(
                lambda: flow, remote_addr=(str(ipaddress.IPv4Address(flow.key[2])), flow.key[3])
            )
        except OSError:
            flow.close()
            return
        if flow.key not in self.datagrams:  # The guest left meanwhile.
            flow.close()

    def _call(self, key: tuple, segment: bytes) -> None:
        call = self.calls.get(key)
        if call:
            call.receive(segment)
        elif (
            segment[13] & (_SYN | _ACK | _RST) == _SYN
            and len(self.calls) < _MOST_TCP
            and self._allowed(key[2], 6, key[3])
        ):
            self.calls[key] = _Call(self, key, segment)
        elif not segment[13] & _RST:  # So that the guest's program need not wait for nothing.
            guest, port, target, target_port = key
            after = int.from_bytes(segment[4:8], "big") + 1 & _MASK
            self.reply(
                6,
                target,
                guest,
                struct.pack(
                    "!HHIIBBHHH",
                    target_port,
                    port,
                    int.from_bytes(segment[8:12], "big"),
                    after,
                    5 << 4,
                    _RST | _ACK,
                    0,
                    0,
                    0,
                ),
                16,
            )

    def reply(self, kind: int, source: bytes, guest: bytes, segment: bytes, at: int) -> None:
        """``at`` is where the checksum belongs."""
        pseudo = source + guest + struct.pack("!BBH", 0, kind, len(segment))
        check = checksum(pseudo + segment) or (0xFFFF if kind == 17 else 0)
        segment = segment[:at] + struct.pack("!H", check) + segment[at + 2 :]
        header = (
            struct.pack("!BBHHHBBH", 0x45, 0, 20 + len(segment), random.getrandbits(16), 0x4000, 64, kind, 0)
            + source
            + guest
        )
        self._send(header[:10] + struct.pack("!H", checksum(header)) + header[12:] + segment)

    def tick(self, now: float) -> None:
        for call in list(self.calls.values()):
            call.tick(now)
        for flow in list(self.datagrams.values()):
            if now - flow.used > _UDP_IDLE:
                flow.close()

    def close(self) -> None:
        for call in list(self.calls.values()):
            call.close()
        for flow in list(self.datagrams.values()):
            flow.close()
        for task in self._opening:
            task.cancel()
