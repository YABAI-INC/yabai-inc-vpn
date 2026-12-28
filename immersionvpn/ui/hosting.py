"""The part of the window that hosts a server for others. See hosting/host.py for how."""

from __future__ import annotations

import logging

from ..core import system
from ..core.i18n import N_, tr
from ..hosting import directory
from ..hosting.host import HIDDEN, LISTED, OFF, Host, Plan, Status, choose_port, port_problem
from ..vpn import rights

log = logging.getLogger(__name__)

DISCONNECT_FIRST = N_("Disconnect from the VPN first. Guests need your own connection.")
UNBLOCK_FIRST = N_("The kill switch blocks the internet. Unblock it first.")
ENDED = N_("Hosting stopped because you connected to a VPN.")
DIARY = "guests.log"


class Hosting:
    """Used only as a part of window.MainWindow, which holds the state."""

    def why_not_host(self) -> str:
        """In English, to be translated."""
        return (
            directory.NO_LIST
            if not directory.address()
            else DISCONNECT_FIRST
            if self.process
            else UNBLOCK_FIRST
            if self.walled
            else ""
        )

    def host_status(self) -> Status:
        return self.host.count() if self.host else self.last_host

    def start_hosting(self) -> None:
        """Only after the user has agreed to what it means."""
        settings = self.storage.settings
        if self.host or self.why_not_host() or not settings.host_accepted:
            return
        if settings.host_port and not self._port_is_free():
            return
        identity = directory.Identity.read(self.storage.load_host())
        if not identity:
            identity = directory.Identity.new()
            self.storage.save_host({"token": identity.token, "key": identity.key})
        if not settings.host_port:  # The same every time, for whoever sets up a router by hand.
            settings.host_port = choose_port()
            self.storage.save_settings()
            self.host_page.show_choices(settings)
        self.host_step = "" if not system.WINDOWS or self.rights.quiet() else rights.ASKING
        host = Host(
            Plan(
                identity,
                settings.host_port,
                settings.host_guests,
                settings.host_speed,
                self.storage.folder / DIARY,
                self._firewall,
            ),
            lambda: self._send(self._host_state, host),
        )
        self.host = host
        host.start()
        self._show_host()

    def _firewall(self, task: str, port: int = 0) -> None:
        """Called from the host's thread."""
        if not system.WINDOWS:
            return
        if port:
            self.rights.ask(task, port=port)
        elif self.rights.quiet():  # Otherwise the helper is gone, and has removed it itself.
            self.rights.ask(task)

    def stop_hosting(self, because: str = "") -> None:
        if self.host:
            self._host_ended = because
            self.host.stop()

    def _on_host_state(self, host: Host) -> None:
        if host is not self.host:
            return
        status = host.count()
        self.host_step = ""
        if status.state == OFF:
            self.host = None
            status.problem = status.problem or self._host_ended
            self._host_ended = ""
            if status.problem:
                self.say(tr("Hosting stopped"), tr(status.problem), only_hidden=True)
        self.last_host = status
        self._show_host()
        self._show_tray()

    def _show_host(self) -> None:
        status = self.host_status()
        if (self.host is not None) != self._host_timer.isActive():
            self._host_timer.start() if self.host else self._host_timer.stop()
        self.view_switch.mark(2, status.state in (LISTED, HIDDEN))
        self.host_page.show_status(status, self.host_step, self.why_not_host())

    def _agree_to_host(self, on: bool) -> None:
        self._host_setting("host_accepted", on)
        self._show_host()

    def _host_setting(self, name: str, value: object) -> None:
        setattr(self.storage.settings, name, value)
        self.storage.save_settings()
        if name == "host_port":
            self._port_is_free()

    def _port_is_free(self) -> bool:
        """Said at once, and before anybody is asked for administrator rights."""
        if self.host:
            return True
        port = self.storage.settings.host_port
        problem = port_problem(port) if port else ""
        self.last_host = Status(problem=problem)
        self._show_host()
        return not problem
