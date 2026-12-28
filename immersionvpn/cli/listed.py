"""Commands about servers: listing, testing, marking and filtering them."""

from __future__ import annotations

import copy
from collections.abc import Iterable
from pathlib import Path


from ..core import countries, i18n
from ..finding import services, sources
from ..finding.filters import Filters
from ..finding.servers import Server
from ..finding.tester import verdict
from ..ui.columns import COLUMNS, LAST, cell_text, sort_value
from ..ui.widgets import status_text
from .words import (
    Ask,
    Refused,
    Say,
    Work,
    changed_filters,
    counted,
    country_of,
    free,
    one_of,
    pairs,
    spell,
    table,
)

SHOWN = 25  # Servers in a list, unless more are asked for.


class ServerCommands:
    """Mixed into Commands."""

    def _facts(self, server: Server) -> dict:
        result, settings = self.storage.results.get(server.key), self.storage.settings
        gate = server.source == sources.GATE
        return {
            "server": server.hostname,
            "address": server.ip,
            "country": server.country_code,
            "country_name": countries.name(server.country_code, server.country),
            "protocol": server.config.proto,
            "port": server.config.port,
            "source": server.source,
            "status": result.status if result else "untested",
            "ping": result.ping if result else None,
            "speed": round(result.speed, 1) if result and result.speed else None,
            "services": {
                key: verdict(server, result, services.ALL[key])
                for key in result.services
                if key in services.ALL
            }
            if result
            else {},
            "exit_address": result.address if result else "",
            "exit_country": result.country if result else "",
            "tests_passed": result.good if result else 0,
            "tests": result.tried if result else 0,
            "tested": result.time if result else None,
            "users": server.sessions if gate else None,
            "uptime_hours": server.uptime_ms // 3_600_000 if gate else None,
            "claimed_speed": round(server.speed_mbps) if server.speed_bps else None,
            "logs": server.log_policy,
            "operator": server.operator,
            "message": server.message,
            "favourite": server.key in settings.favourites,
            "hidden": server.key in settings.hidden,
        }

    def _cells(self, server: Server, keys: Iterable[str]) -> list[str]:
        result = self.storage.results.get(server.key)
        star = server.key in self.storage.settings.favourites
        return [cell_text(key, server, result, star) for key in keys]

    def _table(self, servers: list[Server]) -> str:
        offered = [service.key for service in services.wanted(self.storage.settings)]
        keys = ["star", "country", "name", "status", "ping", "speed", *offered, "users", "protocol"]
        titles = {column.key: column.title for column in COLUMNS}
        with i18n.in_english():
            return table([titles[key] for key in keys], [self._cells(server, keys) for server in servers])

    def do_countries(self) -> Work:
        yield from self._loaded()
        counts: dict[str, int] = {}
        for server in self.window.servers:
            if server.country_code:
                counts[server.country_code] = counts.get(server.country_code, 0) + 1
        chosen = self.storage.settings.country
        data = [
            {"country": code, "name": self._place_name(code), "servers": count, "chosen": code == chosen}
            for code, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        ]
        return table(
            ("", "Code", "Country", "Servers"),
            [
                ("*" if each["chosen"] else "", each["country"], each["name"], each["servers"])
                for each in data
            ],
        ), data

    def do_country(self, where: str | None = None) -> tuple:
        if where is not None:
            code = "" if where.lower() in ("none", "any", "") else country_of(where)
            if not code and where.lower() not in ("none", "any", ""):
                raise Refused(f"There is no country “{where}”.")
            if code != self.storage.settings.country:
                self._choose_country(code)
        code = self.storage.settings.country
        return self._place_name(code) if code else "No country is chosen.", {"country": code}

    def do_servers(
        self,
        country: str | None = None,
        search: str | None = None,
        all: bool = False,
        sort: str | None = None,
        descending: bool = False,
        limit: int | None = None,
        csv: str | None = None,
        force: bool = False,
    ) -> Work:
        yield from self._loaded()
        page, settings, results = self.window.advanced, self.storage.settings, self.storage.results
        filters = Filters(hide_unusable=False) if all else copy.deepcopy(page.filters)
        if country:
            code = country_of(country)
            if not code:
                raise Refused(f"There is no country “{country}”.")
            filters.countries = [code]
        words = search if search is not None else "" if all else page.search_box.text()
        rows = [
            server
            for server in self.window.servers
            if server.key not in settings.hidden
            and filters.fits(
                server, results.get(server.key), search=words, favourite=server.key in settings.favourites
            )
            and filters.passes(server, results.get(server.key))
        ]
        key = one_of(sort, [column.key for column in COLUMNS], "column") if sort else "status"
        wanted, known, unknown = services.wanted(settings), [], []
        for server in rows:
            value = sort_value(
                key, server, results.get(server.key), server.key in settings.favourites, wanted
            )
            (unknown if value is LAST else known).append((value, server.hostname, server))
        known.sort(key=lambda item: item[:2], reverse=descending)
        rows = [item[2] for item in (*known, *unknown)]
        if csv:
            page.export_csv(free(csv, force), rows[: limit or None])
            return f"Saved {counted(len(rows[: limit or None]), 'server')} to {csv}", {
                "file": csv,
                "servers": len(rows[: limit or None]),
            }
        with i18n.in_english():
            data = [self._facts(server) for server in rows[: limit or None]]
        if not rows:
            return "No servers match. “--all” ignores the filters.", data
        most = SHOWN if limit is None else limit or len(rows)
        text = self._table(rows[:most]) + f"\n\n{len(rows)} of {counted(len(self.window.servers), 'server')}"
        return text + (
            f", of which {most} are shown. “--limit 0” shows all." if len(rows) > most else "."
        ), data

    def do_server(self, name: str, save: str | None = None, force: bool = False) -> Work:
        yield from self._loaded(lambda: bool(self._server(name)))
        server = self._servers([name])[0]
        if save:
            free(save, force)
            own = server.source == sources.OWN and server.config.key
            if (server.config.password or own) and not (
                yield Ask(
                    "This profile holds your password or private key, and anyone who can open the "
                    "file can read them. Save it?"
                )
            ):
                raise Refused("Nothing was saved.")
            Path(save).write_text(self.window.config_for(server), encoding="utf-8", newline="\n")
            return f"Saved to {save}", {"file": save}
        result = self.storage.results.get(server.key)
        with i18n.in_english():
            data, keys = (
                self._facts(server),
                (
                    "country",
                    "status",
                    "ping",
                    "speed",
                    "users",
                    "protocol",
                    "exit",
                    "record",
                    "claimed",
                    "uptime",
                    "operator",
                    "source",
                    "tested",
                ),
            )
            titles = {column.key: column.title for column in COLUMNS}
            rows = [
                ("Server", server.hostname),
                ("Address", server.ip),
                *zip((titles[key] for key in keys), self._cells(server, keys)),
                ("Keeps logs", server.log_policy),
                ("Message", server.message),
                *(
                    (services.ALL[key].name, status_text(answer, result.services[key][1]))
                    for key, answer in data["services"].items()
                ),
            ]
            text = pairs((title, " ".join(value.split())) for title, value in rows if value not in ("", "–"))
        return text, data

    def _stop_test(self) -> Work:
        self.window.cancel_test()
        while self.window.cancel:
            yield

    def do_test(self, what: list[str], filtered: bool = False, stop: bool = False) -> Work:
        window = self.window
        if stop:
            running = window.cancel is not None
            yield from self._stop_test()
            return "Stopped." if running else "No test is running.", {"stopped": running}
        if window.process:
            raise Refused("Disconnect first. Through a VPN, the results would describe the wrong connection.")
        yield from self._loaded(
            lambda: all(self._server(name) or self._listed(country_of(name)) for name in what)
        )
        quick, servers = not filtered, []
        if filtered:
            servers = window.advanced._to_test()
        elif not what:
            if not self.storage.settings.country:
                raise Refused("Say which country or servers, or choose a country first.")
            servers = window.in_country()
        for name in what:
            if server := self._server(name):
                servers, quick = [*servers, server], False
            elif (code := country_of(name)) and (listed := self._listed(code)):
                servers += listed
            else:
                raise Refused(f"No servers are listed for “{name}”.")
        servers = list({server.key: server for server in servers}.values())
        if not servers:
            raise Refused("There are no servers to test.")
        if window.cancel:  # One that the app has begun by itself.
            yield from self._stop_test()
        window.test(window.likeliest(servers), quick=quick, time_all=not quick and not filtered)
        number, done = window.test_number, -1
        try:
            while window.cancel and window.test_number == number:
                if len(window.tested) // 10 != done // 10:
                    done = len(window.tested)
                    yield Say(f"{done} of {len(servers)} tested")
                yield
        except GeneratorExit:
            if window.test_number == number:
                window.cancel_test()
            raise
        best = window.rank(servers, self.storage.results)
        with i18n.in_english():
            data = [self._facts(server) for server in servers]
        working = sum(each["status"] == "ok" for each in data)
        text = f"{working} of {counted(len(servers), 'server')} work."
        return f"{text} The best:\n\n{self._table(best[:10])}" if best else text, data

    def do_refresh(self) -> Work:
        window = self.window
        if window.process:
            raise Refused("Disconnect first.")
        window.load_servers()
        while window.loading:  # This time for all of them.
            yield
        yield from self._loaded()
        return f"{counted(len(window.servers), 'server')} listed.", {"servers": len(window.servers)}

    def _marks(self, name: str, action: str | None, names: list[str]) -> Work:
        """Favourites and hidden servers are both lists of servers' keys."""
        keys, before = getattr(self.storage.settings, name), None
        if action == "clear":
            before, keys[:] = list(keys), []
        elif action:
            yield from self._loaded(lambda: all(map(self._server, names)))
            by_name = {part.casefold(): key for key in keys for part in key.split("|")}
            # What is taken off need not be listed any more.
            chosen = (
                [by_name[each.casefold()] for each in names if each.casefold() in by_name]
                if action == "remove"
                else [server.key for server in self._servers(names)]
            )
            if action == "remove" and len(chosen) < len(names) or not names:
                raise Refused("Say which servers of this list.")
            before = list(keys)
            keys[:] = (
                [key for key in keys if key not in chosen]
                if action == "remove"
                else list(dict.fromkeys([*keys, *chosen]))
            )
        if before is not None:
            self.storage.save_settings()
            self.window.refresh()
        listed = [self.window.find_server(key) or key for key in keys]
        data = [
            {"server": each.hostname, "address": each.ip, "listed": True}
            if isinstance(each, Server)
            else {"server": each.partition("|")[0], "address": each.partition("|")[2], "listed": False}
            for each in listed
        ]
        return table(
            ("Server", "Address", ""),
            [
                (each["server"], each["address"], "" if each["listed"] else "not listed at the moment")
                for each in data
            ],
        ) if data else "There are none.", data

    def do_favourites(self, action: str | None = None, names: list[str] = ()) -> Work:
        return self._marks("favourites", action, names)

    def do_hidden(self, action: str | None = None, names: list[str] = ()) -> Work:
        return self._marks("hidden", action, names)

    def do_filter(self, changes: list[str] = (), reset: bool = False) -> tuple:
        page = self.window.advanced
        filters, search = (Filters(), "") if reset else (page.filters, page.search_box.text())
        if reset or changes:
            page.use_filters(*changed_filters(filters, search, changes))
        data = {**page.filters.save(), "search": page.search_box.text()}
        shown = len(page.model.rows)
        return pairs(
            (name, spell(value)) for name, value in data.items()
        ) + f"\n\n{shown} of {counted(len(self.window.servers), 'server')} shown.", data

    def do_columns(self, action: str | None = None, names: list[str] = ()) -> tuple:
        page = self.window.advanced
        offered = [(number, column) for number, column in enumerate(COLUMNS) if page._offered(column.key)]
        if action:
            keys = [one_of(name, [column.key for _, column in offered], "column") for name in names]
            if not keys or action == "hide" and "name" in keys:
                raise Refused("Say which columns. The server's name always stays.")
            for number, column in offered:
                if column.key in keys:
                    page._show_column(number, action == "show")
        data = [
            {"column": column.key, "title": column.title, "shown": not page.table.isColumnHidden(number)}
            for number, column in offered
        ]
        return table(
            ("", "Column", "Title"),
            [("*" if each["shown"] else "", each["column"], each["title"]) for each in data],
        ), data

    def do_forget(self) -> tuple:
        count = len(self.storage.results)
        self.storage.results.clear()
        self.window.confirmed.forget()
        self.storage.save_results()
        self.window.attempted.clear()
        self.window.refresh()
        return f"Forgot the results of {counted(count, 'server')}.", {"forgotten": count}
