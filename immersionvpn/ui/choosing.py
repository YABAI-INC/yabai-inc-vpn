"""Which servers there are, testing them, and choosing among them. A part of the main window."""

from __future__ import annotations

import logging
import threading
import time

from PyQt6.QtCore import Qt

from ..core.background import Background, ignore
from ..core.storage import FULL_UP, OK, TestResult
from ..finding import netcheck, services, sources, tester
from ..finding.servers import FeedError, Server, parse_feed
from ..vpn import tunnel
from .simple import CHOICES

log = logging.getLogger(__name__)

KNOWN = 4  # Servers offered for connecting with one click.


class Choosing:
    """Used only as a part of window.MainWindow, which holds the state."""

    # -- what is known ------------------------------------------------------

    def find_server(self, key: str) -> Server | None:
        return next((server for server in self.servers if server.key == key), None)

    def in_country(self, code: str = "") -> list[Server]:
        """Servers in this country, or in the chosen one."""
        code, hidden = code or self.storage.settings.country, self.storage.settings.hidden
        return [s for s in self.servers if s.country_code == code and s.key not in hidden]

    def _fresh_results(self) -> dict[str, TestResult]:
        """By server: recent results that say everything the user wants to know."""
        wanted, results = self._wanted(), self.storage.results
        return {
            s.key: r
            for s in self.servers
            if (r := results.get(s.key)) and r.fresh and tester.answers_all(s, r, wanted)
        }

    def _wanted(self) -> list[services.Service]:
        return services.wanted(self.storage.settings)

    def rank(self, servers: list[Server], results: dict[str, TestResult]) -> list[Server]:
        return tester.rank(servers, results, self._wanted())

    def _choices(self) -> list[Server]:
        return self.rank(self.in_country(), self._fresh_results())[:CHOICES]

    def _count_good(self) -> int:
        """Servers in the chosen country that work with every service the user wants."""
        fresh, wanted = self._fresh_results(), self._wanted()
        return sum(
            s.key in fresh and fresh[s.key].status == OK and not tester.missing(s, fresh[s.key], wanted)
            for s in self.in_country()
        )

    def _known(self) -> list[tuple[Server, bool]]:
        """For connecting with one click: the last server and the user's favourites."""
        settings, by_key = self.storage.settings, {server.key: server for server in self.servers}
        keys = dict.fromkeys([settings.last_server, *settings.favourites])
        return [
            (by_key[key], key in settings.favourites)
            for key in keys
            if key in by_key and key not in settings.hidden
        ][:KNOWN]

    # -- the server list ----------------------------------------------------

    def start(self, connect: bool = True) -> None:
        """Begin with the remembered list, and fetch a new one meanwhile. Without ``connect``,
        "Connect when the app starts" does not count, and the chosen country stays."""

        def remembered(_):
            tunnel.warm_up()
            text = self.storage.load_listed()
            try:
                return parse_feed(text) if text else []
            except FeedError:
                return []

        def loaded(servers) -> None:
            self.lists[sources.OWN] = sources.own(self.storage)
            if (servers or self.lists[sources.OWN]) and not self.servers:
                self._listed((sources.GATE, servers))
            self.loading = False
            self._connect_at_start()
            self.load_servers()

        self._at_start = connect and self.storage.settings.connect_at_start
        self.loading = self.started = True
        if connect and not self._at_start:
            self.forget_country()
        self.refresh()
        Background(remembered, loaded, lambda error: loaded([]))

        def home(address) -> None:  # So that "Choose for me" can avoid this country.
            if not self.process and not self.home_address:
                self._learn_home(address)

        Background(lambda _: netcheck.current_address(8, 1), home, lambda error: None)
        self._check_at_start()

    def _connect_at_start(self, all_asked: bool = False) -> None:
        """As soon as servers are known: the first time, none are remembered yet. The small
        sources often answer first, and may have none in the chosen country."""
        if (
            self._at_start
            and self.servers
            and (
                all_asked
                or self.lists.get(sources.GATE)
                or self.find_server(self.storage.settings.last_server)
            )
        ):
            self._at_start = False
            self.connect_again()

    def load_servers(self) -> None:
        if self.loading or self.process:
            return
        self.loading = True
        self.refresh()

        def ended(_) -> None:
            self.loading = False
            self._connect_at_start(all_asked=True)
            self.refresh()

        Background(lambda report: sources.collect(self.storage, report), ended, ended, self._listed)

    def _listed(self, item: tuple[str, list[Server]]) -> None:
        """One source has sent its servers."""
        self.lists[item[0]] = item[1]
        self._use_lists()
        self._connect_at_start()

    def _use_lists(self) -> None:
        chosen = {sources.GATE, sources.OWN, *self.storage.settings.sources}
        self._late = self.cancel is not None
        self._set_servers(
            [server for key in sources.NAMES if key in chosen for server in self.lists.get(key, ())]
        )

    def _set_servers(self, servers: list[Server]) -> None:
        self.servers = servers
        country = self.storage.settings.country
        if len(country) > 2:  # Saved by an older version, which stored the name.
            self.storage.settings.country = next(
                (s.country_code for s in servers if s.country == country), ""
            )
            self.advanced.set_country(self.storage.settings.country)
        self.fill()
        self._auto_test()

    def fill(self) -> None:
        counts: dict[str, tuple[str, int]] = {}
        for server in self.servers:
            if not server.country_code:
                continue  # A profile that has not been tested yet.
            counts[server.country_code] = (server.country, counts.get(server.country_code, ("", 0))[1] + 1)
        self.simple.set_countries(counts, self.storage.settings.country)
        self.advanced.set_servers(self.servers)
        self.refresh()

    def bring_up(self) -> None:
        """Also when the app is opened again while it is only hidden beside the clock."""
        if self.isHidden():
            self.forget_country()
        self.look_for_release()
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()
        self.refresh()

    def forget_country(self) -> None:
        """Whoever opens the app chooses first. Otherwise the country of the last time would be
        tested without anybody having asked. What is already running goes on."""
        idle = not (self.process or self.cancel or self.choosing)
        if idle and self.storage.settings.country:
            self.choose_country("")
            self.fill()

    def choose_country(self, code: str) -> None:
        self.storage.settings.country = code
        self.storage.save_settings()
        self.problem = ""
        self.choosing = False
        self.advanced.set_country(code)
        self._test_anew()

    def _service_ticked(self, key: str, on: bool) -> None:
        """The main screen's choice of services decides what is tested and what is best."""
        chosen = self.storage.settings.services
        if on and key not in chosen:
            chosen.append(key)
        elif not on and key in chosen:
            chosen.remove(key)
        self.storage.save_settings()
        self.problem = ""
        if on:  # Servers already tested may not have been asked about this one.
            self.attempted.clear()
            self.choosing = False
            self._service_timer.start()  # The user may tick several.
        self.refresh()

    def _test_anew(self) -> None:
        """Start over because something else is now wanted."""
        if self.cancel:
            self._restart = True
            self.cancel.set()
        else:
            self._auto_test()
        self.refresh()

    # -- testing ------------------------------------------------------------

    def _auto_test(self) -> None:
        """Test the chosen country, unless good answers are already known."""
        if not self.storage.settings.test_on_start or self.cancel or self.process:
            return
        fresh = self._fresh_results()
        servers = self.in_country()
        new = [s for s in servers if s.key not in fresh and s.key not in self.attempted]
        if self._count_good() < CHOICES and new:
            self.test(self.likeliest(new), quick=True)

    def _test_again(self) -> None:
        if self.cancel:
            self.cancel_test()
        else:
            self.test(self.likeliest(self.in_country()), quick=True)

    def likeliest(self, servers: list[Server]) -> list[Server]:
        """Those that worked before first, because not all can be tested at the same moment."""
        results, netflix = self.storage.results, services.NETFLIX

        def place(server: Server) -> int:
            result = results.get(server.key)
            if netflix in self._wanted() and self.confirmed.look(netflix.key, server.ip):
                return -1
            return 1 if not result else {OK: 0, FULL_UP: 1}.get(result.status, 2)

        return sorted(servers, key=place)

    def test(self, servers: list[Server], quick: bool = False, time_all: bool = False) -> None:
        """``time_all`` measures the speed of every server, not just of the likeliest."""
        if self.cancel or self.process or not servers:
            return
        self.problem = ""
        self._service_timer.stop()  # This test already asks for what was just ticked.
        self.cancel = cancel = threading.Event()
        self.test_number += 1
        number = self.test_number
        self.testing, self.tested = list(servers), set()
        self.attempted.update(server.key for server in servers)
        options = tester.Options.from_settings(
            self.storage.settings, quick, () if quick else self.advanced.filters.wanted(), self.confirmed
        )
        if time_all:
            most = self.storage.settings.RANGES["speed_test_count"][1]
            options.speed_count = max(options.speed_count, min(most, len(servers)))

        Background(lambda _: self.confirmed.fetch(), ignore, ignore)

        def result(item) -> None:
            server, outcome = item
            if number != self.test_number:
                return  # From a test that was abandoned, perhaps to connect.
            self.storage.add_result(server.key, outcome)
            profile = self.storage.profiles.get(server.hostname)
            if (
                server.source == sources.OWN
                and profile
                and outcome.country
                and profile.country != outcome.country
            ):
                profile.country, self._moved = outcome.country, True
            self.tested.add(server.key)
            self._refresh_soon()

        def finished(_) -> None:
            if number == self.test_number:
                self._test_ended()

        started = time.monotonic()
        log.info("Testing %d servers", len(servers))
        Background(
            lambda report: tester.run(
                servers, options, lambda server, outcome: report((server, outcome)), cancel
            ),
            lambda _: (log.info("Test took %.1f s", time.monotonic() - started), finished(_)),
            finished,
            result,
        )
        self.refresh()

    def _test_ended(self) -> None:
        cancelled = self.cancel is not None and self.cancel.is_set()
        self.cancel = None
        self.storage.save_results()
        Background(lambda _: self.confirmed.finish(), ignore, ignore)
        if self._moved:
            self._moved = False
            self.storage.save_profiles()
            self.lists[sources.OWN] = sources.own(self.storage)
            self._use_lists()
        late, self._late = self._late, False
        waiting, self._next = self._next, []
        if waiting:
            self._restart = self.choosing = False
            self.test(waiting)
        elif self._restart:
            self._restart = False
            if self.choosing:
                self.choosing = False
                self.choose_for_me()
            else:
                self._auto_test()
        elif self.choosing:
            self.choosing = False
            if not cancelled:
                self._connect_best(self._choose_from())
        elif late and not cancelled:
            self._auto_test()
        self.refresh()

    def _account_changed(self) -> None:
        """What was found about Netflix was seen by somebody else, or by nobody."""
        for result in self.storage.results.values():
            result.services.pop("netflix", None)
        self.storage.save_results()
        self.attempted.clear()
        if self.process:
            self.check_services()
        elif self.cancel or not self.in_country():
            self._test_anew()
        else:
            self.test(self.likeliest(self.in_country()), quick=True)

    def cancel_test(self) -> None:
        self.choosing = False
        if self.cancel:
            self.cancel.set()
        self.refresh()

    def _abandon_test(self) -> None:
        """Stop listening to a test at once, because the network is about to change."""
        self.choosing = self._restart = False
        self._next = []
        if self.cancel:
            self.cancel.set()
            self.cancel = None
            self.test_number += 1
            self.storage.save_results()

    # -- choosing for the user ----------------------------------------------

    def _choose_from(self) -> list[Server]:
        if self.storage.settings.country:
            return self.in_country()
        # With no country chosen, anywhere but home is worth showing.
        home = self.home_address.country_code if self.home_address else ""
        servers = [
            s for s in self.servers if s.country_code != home and s.key not in self.storage.settings.hidden
        ]
        if not servers:
            return []

        def offers(server: Server) -> int:
            return sum(services.offered_in(s, server.country_code) for s in self._wanted())

        # Wanted services that exist only in some countries narrow that down.
        most = max(map(offers, servers))
        return [server for server in servers if offers(server) == most]

    def choose_for_me(self) -> None:
        """Choose and connect without asking anything else."""
        if self.process or self.choosing or not self._ready_to_connect():
            return
        servers, fresh = self._choose_from(), self._fresh_results()
        self.problem = ""
        if self.cancel:
            self.choosing = True  # The running test will end with a connection.
        elif self.rank(servers, fresh):
            self._connect_best(servers)
        elif not servers:  # From the icon, for example: the chosen country has none right now.
            self._connect_best([])
        else:
            self.choosing = True
            self.test(servers, quick=True)
        self.refresh()

    def _connect_best(self, servers: list[Server]) -> None:
        best = self.rank(self._connectable(servers), self._fresh_results())
        if best:
            self._start_connection(best[: self.storage.settings.fallback_attempts])
        else:
            self.problem = "No working server was found. Try again soon, or choose another country."
            self.refresh()

    def connect_best_shown(self) -> None:
        if self.process or not self._ready_to_connect():
            return
        shown = list(self.advanced.model.rows)
        if self.rank(shown, self._fresh_results()):
            self._connect_best(shown)
        else:
            self.problem = "Test the servers first to find the best one."
            self.refresh()
