"""The line to the terminal, and the work on what arrives through it.

Only this user can reach the app: the line and the key to it are readable by nobody else.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import secrets
import tempfile
import threading
import time
from collections.abc import Generator
from multiprocessing import AuthenticationError
from multiprocessing.connection import Listener, answer_challenge, deliver_challenge
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication

from .. import __version__
from ..core import system
from ..core.background import Background
from ..core.storage import Settings
from ..finding import services
from ..finding import sources
from ..finding.servers import Server
from . import terminal
from .words import Ask, Refused, Say, Work, country_of

log = logging.getLogger(__name__)

STEP = 50  # Milliseconds between two looks at what a command waits for.
LONGEST = 1_000_000
# Commands that only look, unless one of these is given with them.
_LOOKS = {
    "status": (),
    "countries": (),
    "servers": (),
    "server": (),
    "log": (),
    "report": (),
    "window": (),
    "quit": (),
    "disconnect": (),
    "unblock": (),
    "open": (),
    "country": ("where",),
    "favourites": ("action",),
    "hidden": ("action",),
    "filter": ("changes", "reset"),
    "columns": ("action",),
    "services": ("action",),
    "sources": ("action",),
    "profiles": ("action",),
    "tor": ("action",),
    "settings": ("words",),
    "sync": ("folder",),
    "apps": ("action",),
    "host": ("action",),
    "update": ("install",),
}


class _Talk:
    """A command that is being worked on, and the terminal it came from."""

    def __init__(self, name: str, given: dict):
        self.name, self.given = name, given
        self.work: Work | None = None
        self.out: queue.Queue[dict] = queue.Queue()
        self.gone = threading.Event()  # The user has pressed Ctrl+C, or closed the terminal.
        self.waiting = False  # For the user's answer.
        self.answer: object = None
        self.running = False


class Line(QObject):
    _arrived = pyqtSignal(object)
    _answered = pyqtSignal(object, object)

    def __init__(self, window):
        super().__init__(window)
        self.window, self.storage = window, window.storage
        self._talks: list[_Talk] = []
        self._timer = QTimer(self, interval=STEP)
        self._timer.timeout.connect(self._step)
        self._arrived.connect(self._begin)
        self._answered.connect(self._take)
        self._place = self.storage.folder / terminal.PLACE
        self._made: Path | None = None
        self._line: Listener | None = None

    # -- the line ---------------------------------------------------------------

    def listen(self) -> None:
        key = secrets.token_bytes(32)
        try:
            if system.WINDOWS:  # Windows lets only this user write to it.
                address = rf"\\.\pipe\ImmersionVPN-terminal-{secrets.token_hex(16)}"
                self._line = Listener(address, "AF_PIPE")
            else:  # In a folder that only this user can open.
                self._made = Path(tempfile.mkdtemp(prefix="immersionvpn-"))
                address = str(self._made / "line")
                self._line = Listener(address, "AF_UNIX")
            self._place.unlink(missing_ok=True)
            handle = os.open(self._place, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with open(handle, "w", encoding="utf-8") as file:
                json.dump({"address": address, "key": key.hex()}, file)
        except OSError:
            log.exception("The terminal cannot be used")
            return
        threading.Thread(target=self._accept, args=(key,), name="terminal", daemon=True).start()

    def stop(self) -> None:
        """Let no more commands in. Those that are being worked on may still end."""
        if self._line:
            line, self._line = self._line, None
            try:
                self._place.unlink(missing_ok=True)
                if self._made:
                    line.close()  # This also removes its file.
                    self._made.rmdir()
            except OSError:
                log.exception("The line to the terminal could not be removed")

    def _accept(self, key: bytes) -> None:
        line = self._line
        while self._line:
            try:
                pipe = line.accept()
            except OSError:
                time.sleep(0.2)  # It went away before it was let in.
                continue
            threading.Thread(target=self._serve, args=(pipe, key), daemon=True).start()

    def _serve(self, pipe, key: bytes) -> None:
        """In a thread of its own: pass on what is said, in both directions."""
        talk = None
        try:
            with pipe:
                deliver_challenge(pipe, key)
                answer_challenge(pipe, key)
                asked = json.loads(pipe.recv_bytes(LONGEST))
                talk = _Talk(str(asked["command"]), dict(asked["given"]))
                self._arrived.emit(talk)
                while True:
                    try:
                        message = talk.out.get(timeout=0.05)
                    except queue.Empty:
                        if pipe.poll():
                            self._answered.emit(talk, json.loads(pipe.recv_bytes(LONGEST))["answer"])
                        continue
                    pipe.send_bytes(json.dumps(message).encode())
                    if message.get("last"):
                        return
        except (OSError, EOFError, ValueError, KeyError, TypeError, AuthenticationError, RuntimeError):
            if talk:
                talk.gone.set()

    # -- working ----------------------------------------------------------------

    def _begin(self, talk: _Talk) -> None:
        self._talks.append(talk)
        self._timer.start()
        self._advance(talk)

    def _take(self, talk: _Talk, answer: object) -> None:
        if talk.waiting:
            talk.waiting, talk.answer = False, answer
            self._advance(talk)

    def _step(self) -> None:
        for talk in list(self._talks):
            if talk.gone.is_set() and not talk.running:
                self._talks.remove(talk)
                if talk.work:
                    talk.work.close()  # It stops what nobody waits for any more.
            else:
                self._advance(talk)
        if not self._talks:
            self._timer.stop()

    def _advance(self, talk: _Talk) -> None:
        if talk.running or talk.waiting:
            return
        talk.running = True
        try:
            if not talk.work:
                talk.work = self._work(talk)
            while True:
                answer, talk.answer = talk.answer, None
                item = talk.work.send(answer)
                if item is None:
                    return
                if isinstance(item, Ask):
                    talk.waiting = True
                    talk.out.put({"ask": item.text, "secret": item.secret})
                    return
                talk.out.put(
                    {"say": item.text}
                    if isinstance(item, Say)
                    else {"text": item.text, "data": item.data, "more": True}
                )
        except StopIteration as end:
            text, data, *code = end.value
            self._finish(talk, {"text": text, "data": data, "code": code[0] if code else 0})
        except Refused as reason:
            self._finish(talk, {"error": str(reason)})
        except system.Told as reason:  # The app's own words, whose English is the key.
            self._finish(talk, {"error": str(reason)})
        except OSError as error:
            self._finish(talk, {"error": str(error)})
        except Exception as error:
            log.exception("Command %s failed", talk.name)
            self._finish(talk, {"error": f"Something went wrong that should not have: {error!r}"})
        finally:
            talk.running = False

    def _finish(self, talk: _Talk, message: dict) -> None:
        if talk in self._talks:
            self._talks.remove(talk)
        talk.out.put({**message, "last": True})

    def _work(self, talk: _Talk) -> Work:
        """The command itself, once the app can do it."""
        do, given = getattr(self, f"do_{talk.name}", None), talk.given
        if not do:
            raise Refused(f"This app is version {__version__} and does not know that command.")
        looks = talk.name in _LOOKS and not any(given.get(name) for name in _LOOKS[talk.name])
        while not self.window.started and talk.name != "quit":
            if QApplication.activeModalWidget():
                raise Refused("Agree to the notice in the app's window first.")
            yield
        if not looks and QApplication.activeModalWidget():
            raise Refused("A dialog is open in the app's window. Close it first.")
        answer = do(**given)
        if isinstance(answer, Generator):
            answer = yield from answer
        return answer

    def _background(self, work, progress=None) -> Work:
        """Wait for something that takes a while, without holding up the window."""
        ended: list[tuple[object, Exception | None]] = []
        Background(
            work,
            lambda result: ended.append((result, None)),
            lambda error: ended.append((None, error)),
            progress,
        )
        while not ended:
            yield
        result, error = ended[0]
        if error:
            raise error
        return result

    def _loaded(self, enough=lambda: True) -> Work:
        """Wait until VPN Gate's servers are known, and ``enough`` of them. Not for all: mirror
        sites can take long to answer. The small sources often answer first."""
        while self.window.loading and not (self.window.lists.get(sources.GATE) and enough()):
            yield
        if not self.window.servers:
            raise Refused("The server list could not be loaded. Check your internet connection.")

    def _save(self, before: Settings) -> None:
        self.storage.save_settings()
        self.window.settings_changed(before)
        self.window.refresh()

    # -- finding what was meant -------------------------------------------------

    def _server(self, text: str) -> Server | None:
        wanted = text.casefold()
        return next(
            (
                server
                for server in self.window.servers
                if wanted in (server.hostname.casefold(), server.ip, server.key.casefold())
            ),
            None,
        )

    def _servers(self, names: list[str]) -> list[Server]:
        if not names:
            raise Refused("Say which servers.")
        found = [self._server(name) for name in names]
        if None in found:
            raise Refused(f"No listed server is called “{names[found.index(None)]}”.")
        return found

    def _services(self, names: list[str]) -> list[str]:
        """Services by key or name, or all of those that only one country has."""
        if not names:
            raise Refused("Say which services.")
        found = []
        for name in names:
            same = [
                key
                for key, service in services.ALL.items()
                if name.casefold() in (key, service.name.casefold())
            ]
            if not same and (code := country_of(name)):
                same = [service.key for service in services.LOCAL if service.countries == {code}]
            if not same:
                raise Refused(
                    f"There is no service or country with services called “{name}”. "
                    f"“{terminal.NAME} services” lists them."
                )
            found += same
        return list(dict.fromkeys(found))
