"""The public list of servers that users of this app host. Its other end is cloudflare/worker.js.

The list is only a list: guests connect to the hosts themselves. It sees each host's address
from the request, never from what the host says, and calls it back before listing it.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import secrets
from dataclasses import dataclass

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from .. import LIST_URL, __version__
from ..core import system, web
from ..core.i18n import N_
from ..finding.servers import Server
from ..vpn.config import ConfigError, ServerConfig, _wg_key
from ..vpn.wireguard import GUEST

log = logging.getLogger(__name__)

SOURCE = "community"
MOST = 2000  # Entries that are read.
_QUESTION = re.compile(rb"YABAI1 ([0-9a-f]{32})\n")

NO_LIST = N_("The public list does not exist yet, so hosting cannot be used in this version.")
UNREACHABLE = N_(
    "Others cannot reach this computer. In your router, forward the port shown below to "
    "this computer, for UDP and TCP. Some internet providers make this impossible."
)
SHARED = N_(
    "Others cannot reach this computer. Your router has no public address of its own: there is a "
    "second router before it, or your internet provider shares one address among several customers."
)
TAKEN = N_("Another server is already hosted from your internet connection.")
BLOCKED = N_("This server was removed from the public list.")
NO_IPV4 = N_("Hosting needs an internet connection with an IPv4 address.")
NO_ANSWER = N_("The public list is not responding. The app will keep trying.")
_REASONS = {"unreachable": UNREACHABLE, "taken": TAKEN, "blocked": BLOCKED, "ipv4": NO_IPV4}
FINAL = {TAKEN, BLOCKED, NO_IPV4}  # Trying again soon would change nothing.


class ListError(system.Told):
    pass


@dataclass(frozen=True)
class Identity:
    """Who a host is. Kept, so that a server is still the same one tomorrow."""

    token: str  # Only the list and this host know it.
    key: str  # WireGuard's private one.

    @classmethod
    def new(cls) -> Identity:
        return cls(
            secrets.token_hex(32), base64.b64encode(X25519PrivateKey.generate().private_bytes_raw()).decode()
        )

    @classmethod
    def read(cls, data: object) -> Identity | None:
        try:
            token, key = data["token"], _wg_key(data["key"])
        except (TypeError, KeyError, ConfigError):
            return None
        return cls(token, key) if isinstance(token, str) and re.fullmatch("[0-9a-f]{64}", token) else None

    @property
    def public(self) -> str:
        key = X25519PrivateKey.from_private_bytes(base64.b64decode(self.key))
        return base64.b64encode(key.public_key().public_bytes_raw()).decode()

    @property
    def name(self) -> str:
        return name_of(hashlib.sha256(self.token.encode()).hexdigest())


def name_of(number: str) -> str:
    return f"community-{number[:8]}"


def address() -> str:
    """Where the list is, without a slash at its end. Another one can be tried from the source code."""
    return (system.override("YABAI_LIST") or LIST_URL).rstrip("/")


def answer(token: str, line: bytes) -> bytes:
    """What the list asks a host to see that it is there, and is the one it says it is."""
    asked = _QUESTION.fullmatch(line)
    return (
        hmac.digest(token.encode(), b"yabai-check:" + asked[1], "sha256").hex().encode() + b"\n"
        if asked
        else b""
    )


def _ask(method: str, identity: Identity, data: dict) -> dict:
    if not address():
        raise ListError(NO_LIST)
    try:
        page = web.get(
            address() + "/v1/servers",
            {"Authorization": f"Bearer {identity.token}", "Content-Type": "application/json"},
            data=json.dumps(data).encode(),
            method=method,
            ipv4=True,
            follow=False,
            limit=10_000,
        )
        found = json.loads(page.text)
        if page.status == 200 and isinstance(found, dict):
            return found
        reason = found.get("error") if isinstance(found, dict) else ""
    except (web.WebError, ValueError) as error:
        log.warning("The list: %s", error)
        raise ListError(NO_ANSWER) from error
    log.warning("The list answered %s: %s", page.status, reason)
    raise ListError(_REASONS.get(reason, NO_ANSWER) if isinstance(reason, str) else NO_ANSWER)


def join(identity: Identity, port: int, guests: int, most: int, speed: int) -> str:
    """Be listed for a while. Returns the address that others see."""
    found = _ask(
        "PUT",
        identity,
        {
            "key": identity.public,
            "port": port,
            "guests": guests,
            "most": most,
            "speed": speed,
            "version": __version__,
        },
    )
    return str(ipaddress.IPv4Address(str(found.get("ip"))))


def leave(identity: Identity) -> None:
    _ask("DELETE", identity, {})


def listed() -> list[Server]:
    if not address():
        return []
    page = web.get(address() + "/v1/servers", limit=2_000_000)
    if page.status != 200:
        raise web.WebError(f"the list answered {page.status}")
    # A key of our own that changes each time, so that a host cannot recognise a guest by it.
    own = base64.b64encode(X25519PrivateKey.generate().private_bytes_raw()).decode()
    servers = []
    for item in json.loads(page.text)["servers"][:MOST]:
        try:
            servers.append(_server(item, own))
        except (ConfigError, KeyError, TypeError, ValueError) as error:
            log.warning("The list: ignoring a server: %r", error)
    return servers


def _server(item: dict, own: str) -> Server:
    """Only from checked values: whoever runs the list, or changed it, may have sent anything."""
    ip = ipaddress.IPv4Address(item["ip"])
    port, number, country = item["port"], item["id"], item["country"]
    if (
        not ip.is_global
        or type(port) is not int
        or not 1 <= port <= 65535
        or not re.fullmatch("[0-9a-f]{8,64}", number)
        or not re.fullmatch("[A-Z]{2}", country)
    ):
        raise ValueError("invalid entry")

    def count(name: str, most: int) -> int:
        return max(0, min(most, int(item[name])))

    known = country != "XX"  # What Cloudflare calls an address it cannot place.
    config = ServerConfig(
        host=str(ip),
        port=port,
        proto="wireguard",
        cipher="CHACHA20-POLY1305",
        auth="",
        ca=_wg_key(item["key"]),
        key=own,
        addresses=(GUEST,),
        dns=("1.1.1.1", "8.8.8.8"),
    )
    return Server(
        hostname=name_of(number),
        ip=str(ip),
        country=country if known else "Unknown",
        country_code=country if known else "",
        score=0,
        speed_bps=count("speed", 1000) * 1_000_000,
        sessions=count("guests", 1000),
        uptime_ms=count("up", 10**9) * 1000,
        total_users=0,
        log_policy="",
        operator="",
        message="",
        config=config,
        source=SOURCE,
    )
