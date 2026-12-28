"""The command that hosts a server for others."""

from __future__ import annotations

from dataclasses import asdict

from ..hosting.host import LISTED, OFF, STARTING, STOPPING
from ..ui.hostpage import WARNINGS
from .words import Ask, Refused, Say, Work, counted, pairs


class HostCommands:
    """Mixed into Commands."""

    def do_host(self, action: str | None = None) -> tuple | Work:
        if action == "start":
            return self._start_hosting()
        if action == "stop":
            return self._stop_hosting()
        if action == "again":
            if not self.window.host:
                raise Refused("You are not hosting.")
            self.window.host.try_again()
            return "Asked. “yabaivpn host” shows what came of it.", {"asked": True}
        return self._hosting()

    def _hosting(self) -> tuple:
        status = self.window.host_status()
        state = {OFF: "not hosting", LISTED: "hosting"}.get(status.state, status.state)
        rows = [("Hosting", state), ("Problem", status.problem)]
        if status.state != OFF:
            rows += [
                ("Address", status.address),
                ("Port", status.port),
                ("Guests", counted(status.guests, "guest")),
                ("Data used", f"{(status.down + status.up) / 1_000_000:.0f} MB"),
            ]
        return pairs([row for row in rows if row[1] != ""]), asdict(status)

    def _start_hosting(self) -> Work:
        window = self.window
        if window.host:
            raise Refused("You are hosting already.")
        if reason := window.why_not_host():
            raise Refused(reason)
        if not self.storage.settings.host_accepted:
            for name, text in WARNINGS:
                yield Say(f"{name}. {text}")
            if not (yield Ask("Do you understand the risks and want to share your connection?")):
                raise Refused("Nothing was changed.")
            self.storage.settings.host_accepted = True
            self.storage.save_settings()
            window.host_page.agree.setChecked(True)
        window.start_hosting()
        while window.host_status().state == STARTING:
            yield
        status = window.host_status()
        if status.state == OFF:
            raise Refused(status.problem or "The server could not be started.")
        text, data = self._hosting()
        return text, data, 0 if status.state == LISTED else 1

    def _stop_hosting(self) -> Work:
        self.window.stop_hosting()
        while self.window.host_status().state == STOPPING or self.window.host:
            yield
        return "Not hosting.", asdict(self.window.host_status())
