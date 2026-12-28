"""Sign in to a streaming service, in a browser window of its own on the service's real page.

The password goes from the user to the service; this app never sees it. Once the user is signed
in, the app takes over the window's session, which is what a browser would keep, and closes it.

Chrome, Edge and Brave can be asked what their own window holds. That is only possible for a
window started for it, with an empty profile: the user's usual browser is never touched.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import socket
import struct
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from ..core import browser, system, web
from ..core.i18n import N_

log = logging.getLogger(__name__)

NO_BROWSER = N_("Chrome, Edge or Brave is needed to sign in.")
CLOSED = N_("The window was closed before you were signed in.")
PATIENCE = 15 * 60  # Seconds to sign in.


class SignInError(system.Told):
    pass


class _Talk:
    """The small part of the WebSocket protocol that the browser's own answers need."""

    def __init__(self, address: str):
        parts = urlsplit(address)
        self._socket = socket.create_connection((parts.hostname, parts.port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        self._socket.sendall(
            f"GET {parts.path} HTTP/1.1\r\nHost: {parts.netloc}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n".encode()
        )
        self._file = self._socket.makefile("rb")
        if b" 101 " not in self._file.readline():
            raise OSError("the browser did not answer")
        while self._file.readline().strip():
            pass
        self._number = 0

    def _receive(self) -> str:
        whole = b""
        while True:
            head = self._exactly(2)
            size = head[1] & 127
            if size > 125:
                size = int.from_bytes(self._exactly(2 if size == 126 else 8), "big")
            data, kind = self._exactly(size), head[0] & 15
            if kind == 8:
                raise OSError("the browser has closed")
            if kind in (0, 1, 2):
                whole += data
                if head[0] & 128:
                    return whole.decode("utf-8", "replace")

    def _exactly(self, size: int) -> bytes:
        data = self._file.read(size)
        if len(data) != size:
            raise OSError("the browser has closed")
        return data

    def ask(self, method: str, **parameters) -> dict:
        self._number += 1
        data = json.dumps({"id": self._number, "method": method, "params": parameters}).encode()
        size, mask = len(data), os.urandom(4)
        head = bytes([129, 128 | size]) if size < 126 else b"\x81\xfe" + struct.pack("!H", size)
        self._socket.sendall(head + mask + bytes(byte ^ mask[n % 4] for n, byte in enumerate(data)))
        while True:
            answer = json.loads(self._receive())
            if answer.get("id") == self._number:
                return answer.get("result", {})

    def close(self) -> None:
        self._file.close()
        self._socket.close()


def _address(profile: Path) -> str:
    """Where the window can be talked to. It says so in its profile once it has started."""
    try:
        port, path = (profile / "DevToolsActivePort").read_text().split()[:2]
        return f"ws://127.0.0.1:{int(port)}{path}"
    except (OSError, ValueError):
        return ""


def command(program: str, profile: Path, page: str) -> list[str]:
    return [
        program,
        f"--user-data-dir={profile}",
        "--remote-debugging-port=0",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--disable-background-networking",
        "--disable-extensions",
        "--window-size=520,760",
        f"--app={page}",
    ]


def sign_in(
    page: str, inside: tuple[str, ...], kept: tuple[str, ...], folder: Path, cancel: threading.Event
) -> dict[str, str]:
    """Show ``page`` until the user has reached one of the pages ``inside``, which only members
    can see. Visitors get the same cookies, so those alone say nothing. Returns the cookies that
    are to be ``kept``, or nothing if cancelled."""
    host = urlsplit(page).hostname or ""
    program = browser.find()
    if not program:
        raise SignInError(NO_BROWSER)
    folder.mkdir(parents=True, exist_ok=True)
    profile = browser.new_profile(browser.profiles_for(program, folder))
    talk = None
    try:
        browser.start(command(program, profile, page), folder, SignInError(NO_BROWSER))
        started = time.monotonic()
        while time.monotonic() - started < PATIENCE and not cancel.wait(1):
            address = _address(profile)
            if not address:
                if time.monotonic() - started > 40:
                    raise SignInError(NO_BROWSER)
                continue
            try:
                talk = talk or _Talk(address)
                found = {
                    item["name"]: item["value"]
                    for item in talk.ask("Storage.getCookies").get("cookies", ())
                    if ("." + host).endswith("." + item["domain"].lstrip("."))
                }
                pages = [
                    item.get("url", "")
                    for item in talk.ask("Target.getTargets").get("targetInfos", ())
                    if item.get("type") == "page"
                ]
            except (OSError, ValueError, KeyError) as error:
                # A busy browser may take its time. One that has gone refuses to be called again.
                log.info("The sign-in window did not answer: %r", error)
                if talk:
                    talk.close()
                    talk = None
                elif isinstance(error, ConnectionRefusedError):
                    raise SignInError(CLOSED) from error
                continue
            if any(
                address.startswith(tuple(f"https://{host}{path}" for path in inside)) for address in pages
            ) and all(found.get(name) for name in kept):
                return {name: found[name] for name in kept}
            if not pages:  # On a Mac, a browser goes on without a window.
                raise SignInError(CLOSED)
        if not cancel.is_set():
            raise SignInError(CLOSED)
        return {}
    finally:
        if talk:
            try:
                talk.ask("Browser.close")
            except (OSError, ValueError):
                pass  # It closes without an answer.
            talk.close()
        browser.forget(profile)
