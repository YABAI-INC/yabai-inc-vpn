"""Commands about streaming services, sources of servers, own profiles and Tor."""

from __future__ import annotations

import copy


from ..finding import services, sources
from ..vpn import engine
from . import terminal
from .words import Ask, Refused, Say, Work, one_of, spell, table


class SourceCommands:
    """Mixed into Commands."""

    def do_services(self, action: str | None = None, names: list[str] = ()) -> tuple:
        settings = self.storage.settings
        if action:
            keys, before = self._services(names), copy.deepcopy(settings)
            offered = {service.key for service in services.shown(settings)}
            if action in ("add", "tick"):
                offered |= set(keys)
            elif action == "remove":
                offered -= set(keys)
            ticked = [
                key for key in settings.services if key in offered and (action != "untick" or key not in keys)
            ]
            if action == "tick":
                ticked += [key for key in keys if key not in ticked]
            services.offer(settings, offered)
            settings.services = ticked
            self._save(before)
        shown = {service.key for service in services.shown(settings)}
        data = [
            {
                "service": key,
                "name": service.name,
                "countries": sorted(service.countries),
                "offered": key in shown,
                "ticked": key in shown and key in settings.services,
            }
            for key, service in services.ALL.items()
        ]
        return table(
            ("Service", "Name", "Countries", ""),
            [
                (
                    each["service"],
                    each["name"],
                    ",".join(each["countries"]) or "many",
                    "ticked" if each["ticked"] else "offered" if each["offered"] else "",
                )
                for each in data
            ],
        ), data

    def do_sources(self, action: str | None = None, names: list[str] = ()) -> tuple:
        settings = self.storage.settings
        optional = [source.key for source in sources.optional()]
        if action:
            keys = [one_of(name, ["mirrors", *optional], "source") for name in names]
            if not keys:
                raise Refused("Say which sources.")
            before, on = copy.deepcopy(settings), action == "on"
            if "mirrors" in keys:
                settings.use_mirrors = on
            settings.sources = [key for key in optional if (on if key in keys else key in settings.sources)]
            self._save(before)
        counts: dict[str, int] = {}
        for server in self.window.servers:
            counts[server.source] = counts.get(server.source, 0) + 1
        data = [
            {"source": "vpngate", "name": "VPN Gate", "on": True},
            {"source": "mirrors", "name": "VPN Gate's mirror sites", "on": settings.use_mirrors},
            *(
                {"source": source.key, "name": source.name, "on": source.key in settings.sources}
                for source in sources.optional()
            ),
            {"source": "own", "name": "My profiles", "on": True},
        ]
        for each in data:
            each["servers"] = counts.get(sources.OWN if each["source"] == "own" else each["source"], 0)
        return table(
            ("Source", "Name", "", "Servers"),
            [
                (
                    each["source"],
                    each["name"],
                    spell(each["on"]),
                    "" if each["source"] == "mirrors" else each["servers"],
                )
                for each in data
            ],
        ), data

    def do_profiles(
        self, action: str | None = None, names: list[str] = (), username: str | None = None
    ) -> Work:
        window = self.window
        if action and not names:
            raise Refused(
                "Say which files to import." if action == "import" else "Say which profiles to remove."
            )
        if action == "import":
            found, unusable, locked = window.read_profiles(names)
            if locked:
                if not username:
                    raise Refused(
                        f"These profiles need a login: {', '.join(locked)}. Add "
                        "--username NAME; the password is then asked for."
                    )
                password = yield Ask("Password", secret=True)
                unusable += window.unlock_profiles(found, locked, username, password or "")
            if unusable:
                yield Say(f"These could not be used: {', '.join(unusable)}. “{terminal.NAME} log” says why.")
            if not found:
                raise Refused("Nothing was imported.")
            window.add_profiles(found)
        elif action == "remove":
            unknown = [name for name in names if name not in self.storage.profiles]
            if unknown:
                raise Refused(f"There is no profile “{unknown[0]}”.")
            if (
                window.process
                and window.connected_server.hostname in names
                and window.connected_server.source == sources.OWN
            ):
                raise Refused("You are connected through this profile. Disconnect first.")
            mine = [server for server in window.lists.get(sources.OWN, ()) if server.hostname in names]
            window.drop_profiles(mine)
        data = [{"name": name, "country": profile.country} for name, profile in self.storage.profiles.items()]
        return table(
            ("Name", "Country"),
            [
                (each["name"], self._place_name(each["country"]) if each["country"] else "not tested yet")
                for each in data
            ],
        ) if data else "You have no profiles.", data

    def do_tor(self, action: str | None = None) -> Work:
        window = self.window
        if action == "stop":
            window.stop_tor()
        elif action == "start" and not window.tor:
            if not self.storage.settings.use_tor:
                if not (
                    yield Ask(
                        "Tor is only for browsing. Only the browser window that the app "
                        "opens goes through it; everything else keeps showing your real "
                        "address. Turn it on?"
                    )
                ):
                    raise Refused("Tor stays off.")
                self.storage.settings.use_tor = True
                self.storage.save_settings()
            window.toggle_tor()
            said = ""
            try:
                while window.tor_shown[0] == engine.CONNECTING:
                    if window.tor_shown[1] != said:
                        said = window.tor_shown[1]
                        yield Say(f"Connecting to Tor… {said} %")
                    yield
            except GeneratorExit:
                window.stop_tor()
                raise
        state, message = window.tor_shown
        if action == "start" and state != engine.CONNECTED:
            raise Refused(message or "Tor was closed.")
        text = (
            f"The Tor window is open. Websites see {message}."
            if state == engine.CONNECTED
            else "Connecting to Tor…"
            if state == engine.CONNECTING
            else "The Tor window is not open."
        )
        return text, {"state": state, "seen": message if state == engine.CONNECTED else ""}
