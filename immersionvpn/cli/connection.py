"""Commands about the connection."""

from __future__ import annotations

import time

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices

from ..core import countries, i18n, system
from ..finding import services
from ..finding.servers import Server
from ..ui.widgets import status_text
from ..vpn import engine, killswitch, programs
from . import terminal
from .words import Refused, Say, Show, Work, counted, country_of


class ConnectionCommands:
    """Mixed into Commands."""

    def _status(self) -> tuple[str, dict]:
        window = self.window
        with i18n.in_english():
            active = window.process is not None
            data: dict = {
                "running": True,
                "state": window.state if active else engine.DISCONNECTED,
                "country": self.storage.settings.country,
            }
            lines = []
            if active:
                server, (detail, trouble) = window.connected_server, window.connection_detail()
                seen = window.seen_country()
                title = {engine.CONNECTING: "Connecting to", engine.RECONNECTING: "Reconnecting to"}.get(
                    window.state, "Connected to"
                )
                lines.append(f"{title} {countries.name(seen, server.country)} ({server.hostname})")
                lines += [detail] if detail else []
                lines += [usage] if (usage := window.usage()) else []
                found = {
                    key: status_text(services.verdict(services.ALL[key], answer, seen), answer[1])
                    for key, answer in window.services.items()
                }
                lines += [f"{services.ALL[key].name}: {text}" for key, text in found.items()]
                data.update(
                    server=server.hostname,
                    server_address=server.ip,
                    server_country=seen,
                    seen_address=window.address.ip if window.address else None,
                    verified=window.verified,
                    busy=window.is_busy(),
                    problem=detail if trouble else "",
                    seconds=int(time.monotonic() - window.since) if window.since else 0,
                    received=window.traffic[0],
                    sent=window.traffic[1],
                    services={
                        key: {
                            "verdict": services.verdict(services.ALL[key], answer, seen),
                            "text": found[key],
                        }
                        for key, answer in window.services.items()
                    },
                    kill_switch=window.blocking,
                )
            else:
                lines.append("Not connected.")
                data["problem"] = window.problem
                lines += [window.problem] if window.problem else []
                if self.storage.settings.country:
                    lines.append(f"Chosen country: {countries.name(self.storage.settings.country)}")
            data["blocked"] = window.blocked_before or window.blocking and not active
            if data["blocked"]:
                lines.append(f"The kill switch blocks the internet. “{terminal.NAME} unblock” ends that.")
            if window.cancel:
                data["testing"] = {"done": len(window.tested), "total": len(window.testing)}
                lines.append(f"Testing: {len(window.tested)} of {counted(len(window.testing), 'server')}")
            if window.release:
                data["new_version"] = window.release.version
                lines.append(
                    f"Version {window.release.version} is available: “{terminal.NAME} update --install”"
                )
        return "\n".join(lines), data

    def do_status(self, watch: bool = False) -> tuple | Work:
        return self._watch() if watch else self._status()

    def _watch(self) -> Work:
        """Until the user has seen enough."""
        before = None
        while True:
            text, data = self._status()
            steady = {key: value for key, value in data.items() if key not in ("seconds", "received", "sent")}
            if steady != before:
                before = steady
                yield Show(f"[{time.strftime('%H:%M:%S')}] {text}", data)
            yield

    def _need(self, program: programs.Program) -> None:
        if system.MAC and program is programs.WIREGUARD:
            raise Refused("Connecting with a WireGuard profile is not possible on a Mac yet.")
        if not programs.find(program):
            raise Refused(
                f"{program.name} is not installed. “{terminal.NAME} install {program.key}” does that."
            )

    def _choose_country(self, code: str) -> None:
        self.window.choose_country(code)
        self.window.fill()  # The window shows it, too.

    def do_connect(
        self, where: str | None = None, last: bool = False, filtered: bool = False, no_wait: bool = False
    ) -> Work:
        window = self.window
        if bool(where) + last + filtered > 1:
            raise Refused("Choose one: a country or server, --last or --filtered.")
        self._need(programs.OPENVPN)
        yield from self._loaded(lambda: not where or self._server(where) or self._listed(country_of(where)))
        server = self._server(where) if where else None
        code = "" if server or not where else country_of(where)
        if where and not server and not code:
            raise Refused(f"“{where}” is neither a country nor a listed server.")
        if code and not self._listed(code):
            raise Refused(f"No servers in {self._place_name(code)} are listed right now.")
        if last and not (server := window.find_server(self.storage.settings.last_server)):
            raise Refused("The last server is not listed any more.")
        if server and server.config.proto == "wireguard":
            self._need(programs.WIREGUARD)
        if window.process:
            yield Say("Ending the present connection first.")
            yield from self._disconnected()
        if window.cancel and filtered:
            yield from self._stop_test()
        if last:
            window.connect_again()
        elif server:
            window.connect_to(server)
        elif filtered:
            window.connect_best_shown()
        else:
            if code and code != self.storage.settings.country:
                self._choose_country(code)
            window.choosing = False  # Perhaps for the country before.
            window.choose_for_me()
        if no_wait:
            return "Connecting…", {"state": engine.CONNECTING}
        return (yield from self._until_connected())

    def _listed(self, code: str) -> list[Server]:
        return self.window.in_country(code) if code else []

    @staticmethod
    def _place_name(code: str) -> str:
        with i18n.in_english():
            return countries.name(code)

    def _until_connected(self) -> Work:
        window, said = self.window, ""
        try:
            while True:
                if window.choosing:
                    text = f"Testing {counted(len(window.testing), 'server')} to find the best one…"
                elif not window.process:
                    raise Refused(window.problem or "The connection was ended.")
                elif not window.is_busy():
                    text, data = self._status()
                    return text, data, terminal.FAILED if data["problem"] else terminal.OK
                elif window.state == engine.CONNECTED:
                    text = "Checking the connection…"
                else:
                    text = f"Connecting to {window.connected_server.hostname}…"
                    text = "\n".join(filter(None, (text, window.step)))
                if text != said:
                    said = text
                    yield Say(text)
                yield
        except GeneratorExit:  # Ctrl+C. What works already stays.
            if window.choosing:
                window.cancel_test()
            if window.process and window.state != engine.CONNECTED:
                window.disconnect_vpn()
            raise

    def _disconnected(self) -> Work:
        self.window.disconnect_vpn()
        while self.window.process:
            yield

    def do_disconnect(self) -> Work:
        window = self.window
        if window.choosing:
            window.cancel_test()
        if not window.process:
            return "Not connected.", self._status()[1]
        yield from self._disconnected()
        return "Disconnected.", self._status()[1]

    def do_check(self) -> Work:
        window = self.window
        if not window.verified:
            raise Refused("Not connected.")
        while window.checking_services:
            yield
        window.check_services()
        if not window.checking_services:
            raise Refused("None of the ticked services exists in this country.")
        while window.checking_services:
            yield
        return self._status()

    def do_open(self, service: str) -> tuple:
        key = self._services([service])[0]
        if key not in services.SITES:
            raise Refused(f"The address of {services.ALL[key].name} is not known.")
        address = "https://" + services.SITES[key]
        QDesktopServices.openUrl(QUrl(address))
        return f"Opened {address}", {"address": address}

    def do_unblock(self) -> Work:
        window = self.window
        if window.process:
            raise Refused("You are connected. Disconnecting ends the kill switch, too.")
        yield from self._background(
            lambda _: window.rights.unblock() if window.walled or killswitch.exists() else None
        )
        window.blocking = window.blocked_before = False
        window.refresh()
        return "The internet is not blocked.", {"blocked": False}
