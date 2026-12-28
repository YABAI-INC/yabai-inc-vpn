"""What the advanced view's table says in each column, and how it is sorted."""

from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import dataclass


from ..core import countries
from ..core.i18n import N_, tr
from ..core.storage import BROKEN, FULL_UP, OFFLINE, OK, REFUSED, TestResult
from ..finding import services, sources
from ..finding.servers import Server
from ..finding.tester import cost, verdict, waiting_time, works_with
from .widgets import VERDICT_NAMES, status_text

STATUS_NAMES = {
    OK: N_("Works"),
    FULL_UP: N_("Server full"),
    OFFLINE: N_("Offline"),
    BROKEN: N_("No traffic"),
    REFUSED: N_("Login refused"),
}
STATUS_TIPS = {
    OK: N_("The server accepted the connection and passed traffic."),
    FULL_UP: N_(
        "The server is running but full. It refused several attempts, so its speed and "
        "services could not be tested. Places often free up, so try again later."
    ),
    OFFLINE: N_("The server did not answer."),
    BROKEN: N_("The server answered, but no traffic came through."),
    REFUSED: N_("The server did not accept the user name or password."),
}
_STATUS_ORDER = (OK, FULL_UP, REFUSED, BROKEN, OFFLINE)
_SERVICE_ORDER = tuple(VERDICT_NAMES)
LAST = float("inf")


@dataclass(frozen=True)
class Column:
    key: str
    title: str
    tip: str = ""
    right: bool = False


COLUMNS = (
    Column("star", "★", N_("Favourites")),
    Column("country", N_("Country")),
    Column("name", N_("Server")),
    Column("status", N_("Status"), N_("Whether the server accepted the connection and passed traffic")),
    Column("ping", N_("Ping"), N_("Round trip from this computer. Lower is better."), True),
    Column("speed", N_("Speed"), N_("Measured by downloading through the server"), True),
    *(
        Column(service.key, service.name, N_("Whether the service accepts this server"))
        for service in services.ALL.values()
    ),  # Only those offered are shown.
    Column(
        "local",
        N_("Local services"),
        N_(
            "How many streaming services of the server's country accept it. Select a server to "
            "see which ones."
        ),
    ),
    Column("users", N_("Users"), N_("Servers with about 90 users or more are often full"), True),
    Column("protocol", N_("Protocol")),
    Column("exit", N_("Exit address"), N_("The address websites see")),
    Column("record", N_("Track record"), N_("How many of your tests the server passed"), True),
    Column("claimed", N_("Claimed speed"), N_("Reported by VPN Gate. It is rarely accurate."), True),
    Column("uptime", N_("Uptime"), "", True),
    Column("operator", N_("Operator")),
    Column("source", N_("Source"), N_("Who provides this server")),
    Column("tested", N_("Tested"), "", True),
)
INDEX = {column.key: number for number, column in enumerate(COLUMNS)}


def duration(seconds: float) -> str:
    minutes = int(seconds // 60)
    if minutes < 60:
        return tr("{n} min", n=minutes)
    if minutes < 48 * 60:
        return tr("{n} h", n=minutes // 60)
    return tr("{n} days", n=minutes // 1440)


def source_name(key: str) -> str:
    return tr(sources.NAMES[key]) if key == sources.OWN else sources.NAMES[key]


def local_results(server: Server, result: TestResult | None) -> dict[str, list[str]]:
    return {
        service.key: result.services[service.key]
        for service in services.local_to(server.country_code)
        if result and service.key in result.services
    }


def local_working(server: Server, result: TestResult | None) -> int:
    return sum(works_with(server, result, services.ALL[key]) for key in local_results(server, result))


def cell_text(key: str, server: Server, result: TestResult | None, favourite: bool) -> str:
    if key == "star":
        return "★" if favourite else ""
    if key == "country":
        return (
            countries.name(server.country_code, server.country)
            if server.country_code
            else tr("Country unknown")
        )
    if key == "source":
        return source_name(server.source)
    if key == "name":
        return server.hostname
    if key == "users":
        return str(server.sessions) if server.source == sources.GATE else "–"
    if key == "protocol":
        kind = "WireGuard" if server.config.proto == "wireguard" else server.config.proto.upper()
        return f"{kind} {server.config.port}"
    if key == "claimed":
        return tr("{speed} Mbps", speed=f"{server.speed_mbps:,.0f}") if server.speed_bps else "–"
    if key == "uptime":
        return duration(server.uptime_ms / 1000) if server.source == sources.GATE else "–"
    if key == "operator":
        return server.operator
    if not result:
        return "–"
    if key == "status":
        return tr(STATUS_NAMES.get(result.status, "–"))
    if key == "ping":
        return tr("{ping} ms", ping=result.ping) if result.ping is not None else "–"
    if key == "speed":
        return tr("{speed} Mbps", speed=f"{result.speed:.1f}") if result.speed else "–"
    if key in services.ALL:
        found = result.services.get(key)
        return status_text(verdict(server, result, services.ALL[key]), found[1] if found else "")
    if key == "local":
        tested = local_results(server, result)
        if tested and all(found[0] == services.ERROR for found in tested.values()):
            return tr(VERDICT_NAMES[services.ERROR])
        return f"{local_working(server, result)}/{len(tested)}" if tested else "–"
    if key == "exit":
        return f"{result.address} ({result.country})" if result.address else "–"
    if key == "record":
        return f"{result.good}/{result.tried}" if result.tried else "–"
    return duration(max(0, time.time() - result.time))


def why_empty(key: str, server: Server, result: TestResult | None) -> str:
    """Why a cell has no measurement. Empty if it has one."""
    if (
        key not in ("ping", "speed", "local", "exit", *services.ALL)
        or cell_text(key, server, result, False) != "–"
    ):
        return ""
    if key in services.ALL and not services.offered_in(services.ALL[key], server.country_code):
        return tr("This service is not offered in the server's country.")
    if not result:
        return tr("Not tested yet.")
    if result.status != OK:
        return tr(STATUS_TIPS.get(result.status, "The server did not answer."))
    if key == "speed":
        return tr(
            "To keep tests short, speed is measured only for the most promising servers. "
            "To measure this one, select it and choose “Test selected”."
        )
    if key == "local" and not services.local_to(server.country_code):
        return tr("There are no services to test for this country.")
    return tr("Not tested yet.")


def sort_value(
    key: str,
    server: Server,
    result: TestResult | None,
    favourite: bool,
    wanted: Iterable[services.Service] = services.MAJOR,
):
    """Smaller is better. Unknown values are LAST in either direction."""
    if key == "star":
        return not favourite
    if key in ("country", "name", "operator", "source"):
        return cell_text(key, server, result, favourite).lower() or LAST
    if key in ("users", "uptime") and server.source != sources.GATE:
        return LAST
    if key == "users":
        return server.sessions
    if key == "protocol":
        return server.config.proto, server.config.port
    if key == "claimed":
        return server.speed_bps or LAST
    if key == "uptime":
        return server.uptime_ms
    if not result:
        return LAST
    if key == "status":
        return (
            (_STATUS_ORDER.index(result.status), cost(server, result, wanted))
            if result.status in _STATUS_ORDER
            else LAST
        )
    if key == "ping":
        return LAST if result.ping is None else result.ping
    if key == "speed":
        return result.speed or LAST
    if key in services.ALL:
        answer = verdict(server, result, services.ALL[key])
        return (
            (_SERVICE_ORDER.index(answer), waiting_time(server, result)) if answer in _SERVICE_ORDER else LAST
        )
    if key == "local":
        return (
            (-local_working(server, result), waiting_time(server, result))
            if local_results(server, result)
            else LAST
        )
    if key == "exit":
        return result.address or LAST
    if key == "record":
        return (result.good / result.tried, result.good) if result.tried else LAST
    return -result.time
