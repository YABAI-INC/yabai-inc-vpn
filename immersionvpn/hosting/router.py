"""Ask the home router to let guests through, which most can do by themselves (UPnP)."""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
import time
import urllib.parse
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterable
from xml.sax.saxutils import escape

from ..core import web

log = logging.getLogger(__name__)

_EVERYBODY = "239.255.255.250", 1900
_GATEWAYS = (
    "urn:schemas-upnp-org:device:InternetGatewayDevice:1",
    "urn:schemas-upnp-org:device:InternetGatewayDevice:2",
)
_SERVICES = ("WANIPConnection:2", "WANIPConnection:1", "WANPPPConnection:1")
_LEASE = 2 * 60 * 60  # It forgets us by itself if this program crashes.
_ONLY_FOR_EVER = "725"
OCCUPIED = "718"  # Another device has this port.


class RouterError(OSError):
    pass


class Router:
    def __init__(self, control: str, service: str, here: str):
        self._control, self._service, self._here = control, service, here

    def _ask(self, action: str, **values: object) -> str:
        words = "".join(f"<{name}>{escape(str(value))}</{name}>" for name, value in values.items())
        body = (
            '<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:{action} xmlns:u="{self._service}">{words}</u:{action}></s:Body></s:Envelope>'
        )
        page = web.get(
            self._control,
            {
                "Content-Type": 'text/xml; charset="utf-8"',
                "SOAPAction": f'"{self._service}#{action}"',
                "Accept-Encoding": "identity",
            },
            timeout=6,
            data=body.encode(),
            limit=100_000,
            follow=False,
        )
        if page.status != 200:
            code = re.search(r"<errorCode>\s*(\d+)", page.text)
            raise RouterError(code[1] if code else str(page.status))
        return page.text

    def open(self, port: int, name: str) -> None:
        done = []
        for kind in ("UDP", "TCP"):
            values = dict(
                NewRemoteHost="",
                NewExternalPort=port,
                NewProtocol=kind,
                NewInternalPort=port,
                NewInternalClient=self._here,
                NewEnabled=1,
                NewPortMappingDescription=name,
            )
            try:
                self._ask("AddPortMapping", **values, NewLeaseDuration=_LEASE)
            except RouterError as error:
                if str(error) != _ONLY_FOR_EVER:
                    self.close(port, done)  # Not the other one, which may be another device's.
                    raise
                self._ask("AddPortMapping", **values, NewLeaseDuration=0)
            done.append(kind)

    def close(self, port: int, kinds: Iterable[str] = ("UDP", "TCP")) -> None:
        for kind in kinds:
            try:
                self._ask("DeletePortMapping", NewRemoteHost="", NewExternalPort=port, NewProtocol=kind)
            except OSError as error:
                log.info("Router: %s", error)

    def is_last(self) -> bool:
        """Whether nothing else shares its address on the internet. Opening a port here is of no
        use behind a second router, or if the provider gives many customers one address."""
        found = re.search(r"<NewExternalIPAddress>\s*([\d.]+)", self._ask("GetExternalIPAddress"))
        try:
            return ipaddress.IPv4Address(found[1]).is_global if found else True
        except ValueError:
            return True  # Unknown.


def find(here: str, seconds: float = 3) -> Router | None:
    """``here`` is this computer's address in the home network."""
    for place in _answers(here, seconds):
        try:
            if router := _read(place, here):
                return router
        except (OSError, ValueError, ElementTree.ParseError) as error:
            log.info("Router: %s", error)
    return None


def _answers(here: str, seconds: float):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as line:
        line.bind((here, 0))
        line.settimeout(0.5)
        for _ in range(2):  # One may get lost.
            for kind in _GATEWAYS:
                line.sendto(
                    (
                        f"M-SEARCH * HTTP/1.1\r\nHOST: {_EVERYBODY[0]}:{_EVERYBODY[1]}\r\n"
                        f'MAN: "ssdp:discover"\r\nMX: 1\r\nST: {kind}\r\n\r\n'
                    ).encode(),
                    _EVERYBODY,
                )
        until, seen = time.monotonic() + seconds, set()
        while time.monotonic() < until:
            try:
                data, (sender, _) = line.recvfrom(4096)
            except TimeoutError:
                continue
            except OSError:
                return
            found = re.search(rb"(?im)^location:\s*(http://\S+)", data)
            place = found[1].decode("ascii", "replace") if found else ""
            # Any device at home may answer. It can only name itself.
            if (
                place
                and place not in seen
                and urllib.parse.urlsplit(place).hostname == sender
                and ipaddress.IPv4Address(sender).is_private
            ):
                seen.add(place)
                yield place


def _read(place: str, here: str) -> Router | None:
    page = web.get(place, {"Accept-Encoding": "identity"}, timeout=6, limit=500_000, follow=False)
    if page.status != 200 or "<!ENTITY" in page.text:
        return None
    tree = ElementTree.fromstring(page.body)
    for wanted in _SERVICES:
        for each in tree.iter():
            if not each.tag.endswith("}service"):
                continue
            values = {part.tag.rsplit("}")[-1]: (part.text or "").strip() for part in each}
            if values.get("serviceType") == f"urn:schemas-upnp-org:service:{wanted}":
                control = urllib.parse.urljoin(place, values.get("controlURL", ""))
                if urllib.parse.urlsplit(control).netloc == urllib.parse.urlsplit(place).netloc:
                    return Router(control, values["serviceType"], here)
    return None
