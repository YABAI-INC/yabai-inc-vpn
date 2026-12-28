"""The server that guests connect to. It speaks WireGuard, so they use the usual program.

Any guest may come in who knows the server's public key, which the list publishes, and each guest
makes a key of its own. See https://www.wireguard.com/protocol/ for the messages, and
wireguard.py for the other end.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import secrets
import struct
import time
from collections import deque
from collections.abc import Callable

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

from ..core import system
from ..vpn.wireguard import BYE, DATA, FIRST, SECOND, Handshake, derive, digest, mac
from .relay import Pace, Relay

log = logging.getLogger(__name__)

_KEY_SECONDS = 180  # So long may one set of keys be used; the guest renews it after 120.
_SILENT_SECONDS = 80  # Guests say something at least every 25.
_QUIET_SECONDS = 10  # We have to answer within this time, or the guest thinks we are gone.
_NEW_SECONDS = 30  # Who has just come may only be testing the server.
_SPARE = 4  # Places for those, on top of the others.
_PER_ADDRESS = 3
_GREETINGS_PER_SECOND = 40
_WAITING = 64
_MEMORY = 2048  # How far packets may overtake each other.


class _Keys:
    """One handshake's result."""

    def __init__(self, guest: _Guest, who: bytes, theirs: bytes, come: bytes, go: bytes):
        self.guest, self.who, self.theirs = guest, who, theirs
        self.come, self.go = ChaCha20Poly1305(come), ChaCha20Poly1305(go)
        self.made = time.monotonic()
        self.count = 0
        self._highest, self._seen = -1, 0

    def fresh(self, now: float) -> bool:
        return now - self.made < _KEY_SECONDS

    def is_new(self, number: int) -> bool:
        """Whether this packet has not been here before. Somebody may have recorded it."""
        if number > self._highest:
            self._seen = (self._seen << min(number - self._highest, _MEMORY) | 1) & (1 << _MEMORY) - 1
            self._highest = number
            return True
        bit = 1 << self._highest - number if self._highest - number < _MEMORY else 0
        if not bit or self._seen & bit:
            return False
        self._seen |= bit
        return True


class _Guest:
    def __init__(self, server: GuestServer, address: tuple[str, int]):
        self.server, self.address = server, address
        self.keys: _Keys | None = None  # In use, once the guest has shown that it has them.
        self.stamp = b""
        self.since = self.heard = self.said = time.monotonic()
        self.down = self.up = 0
        self.relay = Relay(self.send, server.pace, server.allowed)

    def send(self, packet: bytes) -> None:
        now = time.monotonic()
        if not self.keys or not self.keys.fresh(now):
            return
        self.said = now
        self.down += len(packet)
        self.server.down += len(packet)
        number = struct.pack("<Q", self.keys.count)
        self.keys.count += 1
        packet += bytes(-len(packet) % 16)
        self.server.transport.sendto(
            DATA + self.keys.theirs + number + self.keys.go.encrypt(bytes(4) + number, packet, None),
            self.address,
        )


class GuestServer(asyncio.DatagramProtocol):
    def __init__(
        self,
        key: str,
        most: int,
        speed: float,
        allowed: Callable[[bytes, int, int], bool],
        note: Callable[[str], None] = lambda text: None,
    ):
        """``key`` is the private one. ``note`` is told who came and left."""
        self._key = X25519PrivateKey.from_private_bytes(base64.b64decode(key))
        self._public = self._key.public_key().public_bytes_raw()
        self._most, self.allowed, self._note = most, allowed, note
        self.pace = Pace(speed)
        self.guests: dict[bytes, _Guest] = {}  # By their public key.
        self._waiting: dict[bytes, _Keys] = {}  # Not confirmed yet, by our number for them.
        self._known: dict[bytes, _Keys] = {}
        self._greetings: deque[float] = deque(maxlen=_GREETINGS_PER_SECOND)
        self.down = self.up = 0
        self.transport = None
        self._timer: asyncio.Task | None = None

    # -- being there ----------------------------------------------------------

    def connection_made(self, transport) -> None:
        self.transport = transport
        _ignore_unreachable(transport)
        self._timer = asyncio.create_task(self._tick())

    def error_received(self, error) -> None:
        log.info("Hosting: %r", error)

    def close(self) -> None:
        if self._timer:
            self._timer.cancel()
        for key in list(self.guests):
            self._leave(key)
        if self.transport:
            self.transport.close()

    @property
    def count(self) -> int:
        return len(self.guests)

    async def _tick(self) -> None:
        while True:
            await asyncio.sleep(0.1)
            now = time.monotonic()
            for key, guest in list(self.guests.items()):
                if now - guest.heard > _SILENT_SECONDS:
                    self._leave(key)
                    continue
                guest.relay.tick(now)
                if guest.heard > guest.said and now - guest.said > _QUIET_SECONDS:
                    guest.send(b"")
            for known in (self._waiting, self._known):
                for number, keys in list(known.items()):
                    if not keys.fresh(now) or (known is self._waiting and now - keys.made > 10):
                        del known[number]

    def _leave(self, key: bytes) -> None:
        guest = self.guests.pop(key)
        guest.relay.close()
        self._known = {number: keys for number, keys in self._known.items() if keys.guest is not guest}
        self._note(f"{guest.address[0]}:{guest.address[1]} left, {guest.down} bytes down, {guest.up} up")

    def _has_room(self, key: bytes, address: str, now: float) -> bool:
        if key in self.guests:
            return True
        staying = sum(now - guest.since > _NEW_SECONDS for guest in self.guests.values())
        same = sum(guest.address[0] == address for guest in self.guests.values())
        return staying < self._most and len(self.guests) < self._most + _SPARE and same < _PER_ADDRESS

    # -- what arrives ---------------------------------------------------------

    def datagram_received(self, data, address) -> None:
        if data[:4] == DATA and len(data) >= 32:
            self._data(data, address)
        elif data[:4] == FIRST and len(data) == 148:
            self._greeting(data, address)

    def _greeting(self, data: bytes, address: tuple[str, int]) -> None:
        if not secrets.compare_digest(mac(digest(b"mac1----" + self._public), data[:116]), data[116:132]):
            return  # Does not even know whom it is talking to.
        now = time.monotonic()
        if (
            len(self._greetings) == self._greetings.maxlen
            and now - self._greetings[0] < 1
            or len(self._waiting) >= _WAITING
        ):
            return
        self._greetings.append(now)
        noise = Handshake(self._public)
        once_theirs = data[8:40]
        noise.mix(once_theirs)
        noise.mix_hash(once_theirs)
        try:
            theirs = X25519PublicKey.from_public_bytes(once_theirs)
            who = noise.unseal(noise.mix_key(self._key.exchange(theirs)), data[40:88])
            own = X25519PublicKey.from_public_bytes(who)
            stamp = noise.unseal(noise.mix_key(self._key.exchange(own)), data[88:116])
            if not self._has_room(who, address[0], now):
                return
            guest = self.guests.get(who)
            if guest and stamp <= guest.stamp:
                return  # Recorded earlier, and sent again by somebody.
            if not guest:
                guest = _Guest(self, address)
            once = X25519PrivateKey.generate()
            public = once.public_key().public_bytes_raw()
            noise.mix(public)
            noise.mix_hash(public)
            noise.mix(once.exchange(theirs))
            noise.mix(once.exchange(own))
        except (InvalidTag, ValueError):
            return
        guest.stamp = stamp
        nothing = noise.seal(noise.mix_shared(bytes(32)), b"")
        number = os.urandom(4)
        while number in self._waiting or number in self._known:
            number = os.urandom(4)
        come, go = derive(noise.chain, b"", 2)
        self._waiting[number] = _Keys(guest, who, data[4:8], come, go)
        answer = SECOND + number + data[4:8] + public + nothing
        answer += mac(digest(b"mac1----" + who), answer) + bytes(16)
        self.transport.sendto(answer, address)

    def _data(self, data: bytes, address: tuple[str, int]) -> None:
        number = data[4:8]
        keys = self._known.get(number) or self._waiting.get(number)
        now = time.monotonic()
        if not keys or not keys.fresh(now):
            return
        try:
            packet = keys.come.decrypt(bytes(4) + data[8:16], data[16:], None)
        except InvalidTag:
            return
        if not keys.is_new(int.from_bytes(data[8:16], "little")):
            return
        if number in self._waiting:
            del self._waiting[number]
            if not self._confirm(number, keys, address, now):
                return
        guest = keys.guest
        guest.heard, guest.address = now, address
        if packet.startswith(BYE):
            self._leave(keys.who)
        elif packet:
            guest.up += len(packet)
            self.up += len(packet)
            guest.relay.receive(packet)

    def _confirm(self, number: bytes, keys: _Keys, address: tuple[str, int], now: float) -> bool:
        """The guest really has the keys, so it is where it says it is."""
        known = self.guests.get(keys.who)
        if known:
            keys.guest = known
        elif not self._has_room(keys.who, address[0], now):
            return False
        else:
            self.guests[keys.who] = keys.guest
            keys.guest.since = now
            self._note(f"{address[0]}:{address[1]} came")
        self._known[number] = keys
        if not keys.guest.keys or keys.made >= keys.guest.keys.made:
            keys.guest.keys = keys
        return True


def _ignore_unreachable(transport) -> None:
    """When one guest is gone, Windows says so as an error of the whole socket, and asyncio then
    stops listening to all the others."""
    if not system.WINDOWS:
        return
    import ctypes

    off, size, code = ctypes.c_uint32(0), ctypes.c_uint32(), 0x9800000C  # SIO_UDP_CONNRESET
    socket = transport.get_extra_info("socket")
    if ctypes.WinDLL("ws2_32").WSAIoctl(
        ctypes.c_void_p(socket.fileno()),
        ctypes.c_uint32(code),
        ctypes.byref(off),
        4,
        None,
        0,
        ctypes.byref(size),
        None,
        None,
    ):
        log.warning("Hosting: guests that are gone may stop the server")
