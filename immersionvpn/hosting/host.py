"""Hosting a server: everything that has to be in place, in the right order, and gone afterwards."""
from __future__ import annotations

import asyncio
import errno
import ipaddress
import logging
import os
import random
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .. import APP_NAME
from ..core.i18n import N_
from ..core.system import Told
from ..vpn.killswitch import local_address
from . import directory, router
from .guests import GuestServer
from .relay import may_reach

log = logging.getLogger(__name__)

OFF, STARTING, LISTED, HIDDEN, STOPPING = "off", "starting", "listed", "hidden", "stopping"
AGAIN, SOON = 10 * 60, 2 * 60  # Seconds until the list is told that we are still here.
KEPT_DAYS = 90

PORT_USED = N_("Another program on this computer uses this port. Choose another one.")
PORT_REFUSED = N_("This computer does not let the app use this port. Choose another one.")
PORT_USELESS = N_("The list cannot check this port because it is reserved for email. Choose another one.")
PORT_ELSEWHERE = N_("Your router uses this port for another device. Stop hosting and choose another "
                    "port.")
NOT_STARTED = N_("The server could not be started.")
PORTS = 20000, 49000  # Below those that programs get for a moment.
EVERYWHERE = "0.0.0.0"
_MAIL = 25  # Cloudflare, where the list is, connects to all others.


@dataclass
class Status:
    state: str = OFF
    problem: str = ""  # In English, to be translated.
    address: str = ""  # That others see.
    port: int = 0
    guests: int = 0
    down: int = 0
    up: int = 0
    since: float = 0.0
    router: bool = False  # Whether the router has let us open the port.
    shared: bool = False  # Whether that router is not the last one before the internet.


@dataclass(frozen=True)
class Plan:
    """What the user has decided."""
    identity: directory.Identity
    port: int
    most: int
    speed: int  # Megabits per second.
    diary: Path | None = None
    rules: Callable[[str, int], None] = field(default=lambda task, port=0: None)


class Diary:
    """Who was connected when. If somebody asks the host about a guest's deeds, this is all there
    is to show, so it is kept for a while. It does not say what a guest did."""

    def __init__(self, path: Path | None):
        self._path = path
        if not path or not path.exists():
            return
        try:
            oldest = time.strftime("%Y-%m-%d", time.gmtime(time.time() - KEPT_DAYS * 86400))
            lines = path.read_text("utf-8").splitlines(keepends=True)
            path.write_text("".join(line for line in lines if line[:10] >= oldest), "utf-8")
        except (OSError, ValueError):
            log.exception("Old entries about guests could not be removed")

    def note(self, text: str) -> None:
        if not self._path:
            return
        try:
            with self._path.open("a", encoding="utf-8") as file:
                file.write(f"{time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}  {text}\n")
        except OSError:
            log.exception("A guest could not be noted")


class Host:
    """Runs in a thread of its own. ``changed`` is called from there."""

    def __init__(self, plan: Plan, changed: Callable[[], None] = lambda: None):
        self._plan, self._changed = plan, changed
        self.status = Status(STARTING, port=plan.port)
        self._server: GuestServer | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wake: asyncio.Event | None = None
        self._stopping = self._occupied = False
        self._own: frozenset[bytes] = frozenset()
        self._thread = threading.Thread(target=self._run, name="host", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self, wait: float = 0) -> bool:
        """Whether it has ended."""
        self._stopping = True
        if self.status.state not in (OFF, STOPPING):
            self._say(state=STOPPING, problem="")
        self._nudge()
        if wait:
            self._thread.join(wait)
        return not self._thread.is_alive()

    def try_again(self) -> None:
        """Ask the list now, for example after the router was set up."""
        self._nudge()

    def _nudge(self) -> None:
        if self._loop and self._wake:
            try:
                self._loop.call_soon_threadsafe(self._wake.set)
            except RuntimeError:
                pass  # It has just ended.

    def count(self) -> Status:
        """The present numbers, with everything else."""
        if server := self._server:
            self.status.guests, self.status.down, self.status.up = \
                server.count, server.down, server.up
        return self.status

    def _say(self, **values: object) -> None:
        for name, value in values.items():
            setattr(self.status, name, value)
        self._changed()

    # -- in the thread --------------------------------------------------------

    def _run(self) -> None:
        problem = ""
        try:
            self._plan.rules("open_port", self._plan.port)
            if not self._stopping:
                asyncio.run(self._serve())
        except Told as error:
            problem = str(error)
        except Exception:
            log.exception("Hosting failed")
            problem = NOT_STARTED
        try:
            self._plan.rules("close_port")
        except Exception as error:  # The helper removes it when it ends, too.
            log.warning("The firewall: %r", error)
        self._server = None
        self._say(state=OFF, problem=problem, guests=0)

    async def _serve(self) -> None:
        plan = self._plan
        self._loop, self._wake = asyncio.get_running_loop(), asyncio.Event()
        diary = Diary(plan.diary)
        server = GuestServer(plan.identity.key, plan.most, plan.speed, self._allowed, diary.note)
        try:
            transport, _ = await self._loop.create_datagram_endpoint(
                lambda: server, local_addr=(EVERYWHERE, plan.port))
        except OSError as error:
            raise Told(_refusal(error)) from error
        door, way = None, None
        try:
            try:
                door = await asyncio.start_server(self._answer, EVERYWHERE, plan.port, limit=256)
            except OSError as error:
                raise Told(_refusal(error)) from error
            self._server = server
            self.status.since = time.time()
            while not self._stopping:
                way = await asyncio.to_thread(self._open_router, way)
                pause = await asyncio.to_thread(self._join)
                self._wake.clear()
                if self._stopping:
                    break
                try:
                    async with asyncio.timeout(pause):
                        await self._wake.wait()
                except TimeoutError:
                    pass
        finally:
            server.close()
            if door:
                door.close()
            await asyncio.to_thread(self._go, way)

    def _allowed(self, target: bytes, kind: int, port: int) -> bool:
        return may_reach(target, kind, port, self._own)

    async def _answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """The list calls to see that we can be reached."""
        try:
            async with asyncio.timeout(5):
                line = await reader.readuntil(b"\n")
                writer.write(directory.answer(self._plan.identity.token, line))
                await writer.drain()
        except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            writer.close()

    def _open_router(self, way: router.Router | None) -> router.Router | None:
        """Also again and again: a router may have been restarted, and forgets us after a while."""
        try:
            way = way or router.find(local_address())
            if way:
                way.open(self._plan.port, APP_NAME)
                self.status.shared = not way.is_last()
            self.status.router, self._occupied = bool(way), False
            return way
        except OSError as error:
            log.info("Router: %s", error)
            self._occupied = str(error) == router.OCCUPIED
            self.status.router = False
            return None

    def _join(self) -> int:
        plan, status = self._plan, self.count()
        try:
            address = directory.join(plan.identity, plan.port, min(status.guests, plan.most),
                                     plan.most, plan.speed)
        except ValueError:
            problem = directory.NO_ANSWER
        except directory.ListError as error:
            problem = str(error)
            if problem == directory.UNREACHABLE:
                problem = PORT_ELSEWHERE if self._occupied else \
                    directory.SHARED if status.shared else problem
            if problem in directory.FINAL or problem == directory.NO_LIST:
                raise
        else:
            # Guests must not reach the router's own pages by way of its public address.
            self._own = frozenset({ipaddress.IPv4Address(address).packed})
            if not self._stopping:
                self._say(state=LISTED, problem="", address=address)
            return AGAIN
        if not self._stopping:
            self._say(state=HIDDEN, problem=problem)
        return SOON

    def _go(self, way: router.Router | None) -> None:
        if way:
            way.close(self._plan.port)
        try:
            directory.leave(self._plan.identity)
        except Told as error:
            log.info("Leaving the list: %s", error)  # It forgets us soon by itself.


def _refusal(error: OSError) -> str:
    log.info("Port: %s", error)
    return PORT_REFUSED if error.errno in (errno.EACCES, errno.EPERM) else PORT_USED


def port_problem(port: int) -> str:
    """Why this computer cannot use this port now, in English, or nothing."""
    if port == _MAIL:
        return PORT_USELESS
    try:
        for kind in (socket.SOCK_DGRAM, socket.SOCK_STREAM):
            with socket.socket(socket.AF_INET, kind) as probe:
                if os.name != "nt" and kind == socket.SOCK_STREAM:
                    # As the server does. Otherwise a port is in use for a minute after it was.
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                probe.bind((EVERYWHERE, port))
    except OSError as error:
        return _refusal(error)
    return ""


def choose_port() -> int:
    """One that can be used. Windows keeps whole ranges for itself, different on each computer."""
    for _ in range(50):
        port = random.randint(*PORTS)
        if not port_problem(port):
            break
    return port
