"""End the connections that were open before the VPN.

Windows keeps them on the way they began, for as long as they are used. A browser that is open
goes on talking to a website from the computer's own address: the website sees the old country,
and reloading the page changes nothing. On Linux and Mac they end by themselves.

Closing them makes programs connect again at once, through the VPN. That is only possible for TCP
over IPv4, so what else still comes from the old addresses is held back. The home network is
left alone.

What this cannot do: a browser's HTTP/3 connections move into the VPN by themselves, but the
website may go on believing in the address they began with, until the browser is restarted.

Windows only, with administrator rights.
"""

from __future__ import annotations

import ctypes
import ipaddress
import logging
import socket
import threading
from collections.abc import Iterable, Iterator

from . import layers
from .killswitch import NEARBY

log = logging.getLogger(__name__)

_ROW = 20  # Five numbers: state, our address and port, the other's address and port.
_LISTENING, _CLOSE = 2, 12
_NAMES = ("example.com", "one.one.one.one", "dns.google")  # Any that surely exist.


def homes() -> list[str]:
    """The addresses this computer sends from while there is no VPN. No packet is sent."""
    found = []
    for family, anybody in (socket.AF_INET, "1.1.1.1"), (socket.AF_INET6, "2606:4700:4700::1111"):
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as probe:
                probe.connect((anybody, 443))
                found.append(probe.getsockname()[0])
        except OSError:
            pass  # Not every computer has both.
    return found


def older(table: bytes, homes: Iterable[str], servers: Iterable[str]) -> Iterator[bytes]:
    """The rows of connections from these addresses to the internet, except to the VPN server."""
    homes = set(homes)
    kept = [ipaddress.ip_network(each) for each in (*NEARBY, *servers, *homes) if ":" not in each]
    for at in range(0, len(table) - _ROW + 1, _ROW):
        row = table[at : at + _ROW]
        ours, other = (str(ipaddress.IPv4Address(row[n : n + 4])) for n in (4, 12))
        if (
            ours in homes
            and int.from_bytes(row[:4], "little") != _LISTENING
            and not any(ipaddress.ip_address(other) in network for network in kept)
        ):
            yield row


def _table() -> bytes:
    api, size = ctypes.WinDLL("iphlpapi"), ctypes.c_uint32(0)
    too_small = 122
    for _ in range(5):  # It may grow in between.
        data = ctypes.create_string_buffer(max(size.value, 4))
        error = api.GetTcpTable(data, ctypes.byref(size), False)
        if error != too_small:
            break
    if error:
        raise ctypes.WinError(error)
    return data.raw[4 : 4 + _ROW * int.from_bytes(data.raw[:4], "little")]


def _close(homes: list[str], servers: list[str]) -> None:
    api, closed, failed = ctypes.WinDLL("iphlpapi"), 0, set()
    for row in older(_table(), homes, servers):
        error = api.SetTcpEntry(_CLOSE.to_bytes(4, "little") + row[4:])
        closed += not error
        if error:
            failed.add(error)
    log.info("Connections from before the VPN: %s closed, errors %s", closed, sorted(failed))


def wait_for_names(times: int = 15, pause: float = 1) -> None:
    """Until names can be looked up through the VPN.

    Questions asked while Windows changes over get lost, and fail only after 12 seconds. Firefox
    then believes for a minute that the website does not exist. So nothing may be made to connect
    again before. New questions are not held up by a lost one, so there is one each second.
    """
    works, address, not_from_memory = threading.Event(), 1, 8

    def ask(name: str) -> None:
        if not ctypes.WinDLL("dnsapi").DnsQuery_W(
            name, address, not_from_memory, None, ctypes.byref(ctypes.c_void_p()), None
        ):
            works.set()

    for number in range(times):
        threading.Thread(target=ask, args=(_NAMES[number % len(_NAMES)],), daemon=True).start()
        if works.wait(pause):
            return
    log.info("Names cannot be looked up yet")


class Cut:
    """In force until ``end``, or until this program has ended."""

    def __init__(self, homes: list[str], servers: list[str]):
        """Raises OSError."""
        self._places = layers.Layers(temporary=True)
        try:
            self._places.add()
            self._places.build(layers.older(homes, servers, NEARBY))
            _close(homes, servers)
        except OSError:
            self.end()
            raise

    def end(self) -> None:
        self._places.close()
