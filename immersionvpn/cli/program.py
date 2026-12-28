"""Commands about the app itself: settings, syncing, chosen apps, installing and updating."""

from __future__ import annotations

import copy
import os
import time
from collections.abc import Iterable
from pathlib import Path

from PyQt6.QtCore import QTimer, QUrl
from PyQt6.QtGui import QDesktopServices

from .. import __version__
from ..core import backup, problems, system, updates
from ..core.storage import Settings
from ..vpn import programs, splittunnel
from . import terminal
from .words import SETTINGS, Ask, Refused, Say, Show, Work, free, setting_value, spell, table


class AppCommands:
    """Mixed into Commands."""

    def do_settings(
        self, words: list[str] = (), all: bool = False, without_profiles: bool = False, force: bool = False
    ) -> tuple | Work:
        settings, action, rest = self.storage.settings, words[0] if words else "", words[1:]
        if action == "save" and len(rest) == 1:
            return self._save_settings(rest[0], without_profiles, force)
        if action == "load" and len(rest) == 1:
            return self._load_settings(rest[0], without_profiles)
        before, shown = copy.deepcopy(settings), list(SETTINGS)
        if action == "set" and len(rest) >= 2:
            name, value = rest[0], setting_value(rest[0], " ".join(rest[1:]))
            if name == "start_with_system" and not system.FROZEN:
                raise Refused("Only the finished app can start with the computer.")
            return self._set(name, value)
        if action == "reset" and (rest or all):
            fresh = Settings()
            for name in rest or SETTINGS:
                if name not in SETTINGS:
                    raise Refused(f"There is no setting “{name}”.")
                setattr(settings, name, getattr(fresh, name))
            if all:  # Like "Restore the defaults of all pages".
                for name in (
                    "services",
                    "extra_services",
                    "removed_services",
                    "sources",
                    "split_mode",
                    "sync_folder",
                ):
                    setattr(settings, name, getattr(fresh, name))
            self._save(before)
            shown = rest or shown
        elif len(words) == 1 and action in SETTINGS:
            return spell(getattr(settings, action)), {action: getattr(settings, action)}
        elif len(words) == 1 and action not in ("set", "reset", "save", "load"):
            raise Refused(f"There is no setting “{action}”. “{terminal.NAME} settings” lists them.")
        elif words:
            raise Refused(
                f"“{' '.join(words)}” is not understood. Use: settings [NAME | set NAME "
                "VALUE | reset NAME… | reset --all | save FILE | load FILE]."
            )
        return self._list_settings(shown)

    def _list_settings(self, names: Iterable[str]) -> tuple:
        settings = self.storage.settings
        return table(
            ("Setting", "Value", ""),
            [
                (
                    name,
                    spell(getattr(settings, name))
                    or ("computer" if name in ("language", "theme") else "usual"),
                    SETTINGS[name],
                )
                for name in names
            ],
        ), {name: getattr(settings, name) for name in names}

    def _set(self, name: str, value: object) -> Work:
        settings, before = self.storage.settings, copy.deepcopy(self.storage.settings)
        if (
            name == "use_tor"
            and value
            and not settings.use_tor
            and not (yield Ask("Tor is only for browsing. It is not a VPN. Turn it on?"))
        ):
            raise Refused("Nothing was changed.")
        setattr(settings, name, value)
        self._save(before)
        return self._list_settings([name])

    def _save_settings(self, path: str, without_profiles: bool, force: bool) -> Work:
        free(path, force)
        password = ""
        if self.storage.profiles and not without_profiles:
            password = yield Ask("A password for the VPN profiles in this file", secret=True)
            if not password:
                raise Refused("Your VPN profiles need a password. Leave them out with --without-profiles.")
        text = yield from self._background(lambda _: backup.pack(self.storage, password))
        Path(path).write_text(text, encoding="utf-8", newline="\n")
        return f"Saved to {path}", {"file": path}

    def _load_settings(self, path: str, without_profiles: bool) -> Work:
        try:
            with open(path, encoding="utf-8") as file:
                text = file.read(backup.LIMIT)
        except UnicodeDecodeError:
            raise Refused(backup.UNREADABLE) from None
        password = ""
        if backup.has_profiles(text) and not without_profiles:
            password = yield Ask("The password for the VPN profiles in this file", secret=True)
            if not password:
                raise Refused(
                    "The VPN profiles in it need their password. Leave them out with --without-profiles."
                )
        backup.unpack(self.storage, text, password)
        self.window.settings_arrived()
        return f"Loaded {path}", {"file": path}

    def do_sync(
        self, folder: str | None = None, theirs: bool = False, mine: bool = False, with_profiles: bool = False
    ) -> Work:
        settings, clouds = self.storage.settings, dict(backup.cloud_folders())
        if folder:
            before, password = copy.deepcopy(settings), ""
            path = (
                ""
                if folder.lower() == "off"
                else next((place for name, place in clouds.items() if name.lower() == folder.lower()), folder)
            )
            if path and not (Path(path).is_dir() or Path(path).parent.is_dir()):
                raise Refused(f"There is no folder {path}.")
            if path and with_profiles:
                password = yield Ask(
                    "A password for your VPN profiles, the same on every device", secret=True
                )
                if not password:
                    raise Refused("Syncing your VPN profiles needs a password.")
            if path and path != settings.sync_folder:
                there = (Path(path) / backup.NAME).is_file()
                if there and theirs == mine:
                    raise Refused(
                        "This folder already has settings from another computer. Add "
                        "--theirs to use them here, or --mine to replace them."
                    )
                settings.changed = (0 if theirs else time.time()) if there else settings.changed or 1
            settings.sync_folder = path
            backup.save_password(self.storage, password)
            self._save(before)
        data = {"folder": settings.sync_folder, "found": clouds}
        text = (
            f"Syncs through {settings.sync_folder}"
            if settings.sync_folder
            else "The settings are only on this computer."
        )
        if clouds and not settings.sync_folder:
            text += "\nFound: " + ", ".join(f"{name} ({place})" for name, place in clouds.items())
        return text, data

    def do_apps(self, action: str | None = None, paths: list[str] = ()) -> Work:
        settings = self.storage.settings
        if not splittunnel.supported():
            raise Refused("Choosing apps is only possible on Windows.")
        if action == "running":
            found = yield from self._background(lambda _: splittunnel.own_apps())
            return "\n".join(found), found
        before = copy.deepcopy(settings)
        apps = {path.lower(): path for path in settings.split_apps}
        if action != "remove":
            for path in paths:
                if not path.lower().endswith(".exe") or not os.path.isfile(path):
                    raise Refused(f"{path} is not a program file.")
                apps.setdefault(path.lower(), path)
        elif not paths or any(path.lower() not in apps for path in paths):
            raise Refused("Say which apps of the list to remove, with their whole paths.")
        else:
            for path in paths:
                del apps[path.lower()]
        if action == "add" and not paths:
            raise Refused("Say which program files to add.")
        mode = {"all": splittunnel.OFF, "skip": splittunnel.SKIP, "only": splittunnel.ONLY}.get(
            action, settings.split_mode
        )
        if mode and not apps:
            if action == "remove":
                mode = splittunnel.OFF
            else:
                raise Refused("Say which apps, too: their program files.")
        if mode and not splittunnel.installed():
            yield from self._install_driver()
        settings.split_mode, settings.split_apps = mode, list(apps.values())
        if action:
            self._save(before)
        name = {splittunnel.OFF: "all", splittunnel.SKIP: "skip", splittunnel.ONLY: "only"}[mode]
        text = {
            "all": "All apps use the VPN.",
            "skip": "All apps use the VPN except these:",
            "only": "Only these apps use the VPN:",
        }[name]
        if mode:
            text += "".join(f"\n  {path}" for path in settings.split_apps)
        if self.window.process and (mode, settings.split_apps) != (before.split_mode, before.split_apps):
            text += "\nThis counts from the next connection."
        return text, {"mode": name, "apps": settings.split_apps}

    def _install_driver(self) -> Work:
        if not (
            yield Ask(
                "Choosing apps needs a driver, made and signed by Mullvad, another VPN "
                "service. Download and install it?"
            )
        ):
            raise Refused("Nothing was changed.")
        yield Say("Installing the driver…")
        yield from self._background(lambda _: self.window.rights.install("driver"))

    def do_log(self, lines: int | None = None, follow: bool = False) -> tuple | Work:
        kept = list(self.window.log_lines)
        shown = kept[-lines:] if lines else kept
        if follow:
            return self._follow(shown)
        return "\n".join(shown) or "Nothing has been logged yet.", shown

    def _follow(self, shown: list[str]) -> Work:
        new: list[str] = list(shown)
        self.window.vpn_log.connect(new.append)
        try:
            while True:
                if new:
                    lines = list(new)
                    del new[: len(lines)]
                    yield Show("\n".join(lines), lines)
                yield
        finally:
            self.window.vpn_log.disconnect(new.append)

    def do_install(self, program: str, not_now: bool = False) -> Work:
        window = self.window
        if not_now:
            if program != "openvpn":
                raise Refused("Only updates of OpenVPN are suggested.")
            window.skip_program()
            return "This version is not suggested any more.", {"skipped": programs.OPENVPN.version}
        if window.process:
            raise Refused("Disconnect first. Installing it would end the connection.")
        if program == "driver":
            if not splittunnel.supported():
                raise Refused("Choosing apps is only possible on Windows.")
            if not splittunnel.installed():
                yield from self._install_driver()
            return "The driver is installed.", {"installed": "driver"}
        wanted = programs.ALL[program]
        if programs.find(wanted):
            old = yield from self._background(lambda _: programs.outdated(wanted))
            if not old:
                return f"{wanted.name} is installed.", {"installed": program}
        if not programs.installable():
            raise Refused(f"{wanted.name} has to be installed by hand: {wanted.website}")
        yield Say(f"Downloading and installing {wanted.name}…")
        yield from self._background(lambda _: window.rights.install(program))
        window.show_old_program("")
        return f"{wanted.name} is ready.", {"installed": program}

    def do_uninstall(self, program: str) -> Work:
        if self.window.process:
            raise Refused("Disconnect first.")
        if splittunnel.installed():
            before = copy.deepcopy(self.storage.settings)
            self.storage.settings.split_mode = splittunnel.OFF
            self._save(before)
            yield from self._background(lambda _: self.window.rights.remove_driver())
        return "The driver is not installed.", {"removed": "driver"}

    def do_update(self, install: bool = False) -> Work:
        window = self.window
        release = yield from self._background(lambda _: updates.check())
        if not release:
            return f"No version newer than {__version__} was found.", {"version": __version__, "new": None}
        window.found_release(release)
        data = {"version": __version__, "new": release.version, "page": release.page}
        if not install:
            return (
                f"Version {release.version} is available: {release.page}\n"
                f"“{terminal.NAME} update --install” installs it.",
                data,
            )
        asset = release.file_for(updates.is_portable())
        if not updates.can_install() or not asset:
            raise Refused(f"This copy cannot update itself. Get the new version from {release.page}")
        if window.process and not (yield Ask("This ends your VPN connection. Go on?")):
            raise Refused("Nothing was changed.")
        yield Say(f"Downloading version {release.version}…")
        program = yield from self._background(lambda report: window.fetch_update(asset, report))
        # Once this answer has arrived: the installer replaces the terminal's program, too.
        QTimer.singleShot(1000, lambda: window.make_way(program))
        return (
            f"The app now closes, updates itself to version {release.version} and starts again "
            "in about a minute.",
            data,
        )

    def do_report(self) -> tuple:
        address = problems.report_url("", list(self.window.log_lines))
        QDesktopServices.openUrl(QUrl(address))
        return "Opened in the browser. You see everything there before you send it.", {"address": address}

    def do_window(self, action: str) -> tuple:
        window = self.window
        if action == "hide":
            window.hide()
        elif action == "show":
            window.bring_up()
        else:
            window.set_view(action)
        return "", {"shown": window.isVisible(), "view": window.view}

    def do_quit(self) -> Work:
        """The answer is the end of the line, once everything is disconnected."""
        self.window.quit()
        while True:
            yield
