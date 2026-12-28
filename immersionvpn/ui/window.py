"""The main window: holds both screens, and shows what is going on.

What it does is in four other files: choosing.py finds and tests servers, connecting.py
connects and looks after the connection, hosting.py shares it with others, and updating.py
installs new versions.
"""

from __future__ import annotations

import copy
import logging
import os
import shutil
import threading
from collections import deque

from PyQt6.QtCore import QFileSystemWatcher, QPoint, QRect, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QGuiApplication, QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, __version__
from ..core import backup, countries, i18n, problems, system, updates
from ..core.background import Background, ignore
from ..core.i18n import tr
from ..core.storage import Profile, Settings, Storage
from ..finding import netcheck, services, sources
from ..finding.confirmed import Confirmed
from ..finding.servers import Server
from ..hosting.host import Host, Status
from ..vpn import engine, rights, splittunnel, tor
from ..vpn.config import ConfigError
from . import motion, theme, tray
from .accuracy import AccuracyDialog
from .advanced import AdvancedPage
from .choosing import Choosing
from .connecting import Connecting
from .dialogs import LogDialog, LoginDialog, load_settings_file, save_settings_file, save_text, show_notice
from .hosting import Hosting
from .hostpage import HostPage
from .settings import SettingsDialog
from .simple import SimplePage
from .updating import Updating
from .widgets import ViewSwitch

log = logging.getLogger(__name__)


SIMPLE = QSize(700, 780)  # The simple view does not change its size.
WIDE = QSize(1280, 800)
_ANY = QSize(16777215, 16777215)  # Qt's own largest size.


VIEWS = ("simple", "advanced", "host")


class MainWindow(Choosing, Connecting, Hosting, Updating, QMainWindow):
    # Emitted from other threads. The number says which attempt it is about.
    _vpn_state = pyqtSignal(int, str, str)
    _vpn_traffic = pyqtSignal(int, object, object)  # Too large for what Qt calls an int.
    vpn_log = pyqtSignal(str)
    _tor_state = pyqtSignal(int, str, str)
    _host_state = pyqtSignal(object)
    _problem = pyqtSignal(str)

    def __init__(self, storage: Storage):
        super().__init__()
        self.storage = storage
        self.rights = rights.Rights()
        self.confirmed = Confirmed(storage)
        self.servers: list[Server] = []
        self.lists: dict[str, list[Server]] = {}  # The same, by source.
        self.log_lines: deque[str] = deque(maxlen=1000)
        # The connection
        self.state = engine.DISCONNECTED
        self.connected_server: Server | None = None
        self.address: netcheck.PublicAddress | None = None
        self.home_address: netcheck.PublicAddress | None = None
        self._home_learned = 0.0
        self.verified = False  # Websites were seen to get the VPN's address.
        self.checked = False  # An answer about that has arrived.
        self.services: dict[str, list[str]] = {}  # Checked over the real connection.
        self.checking_services = False
        self.problem = ""
        self.step = ""  # What connecting is waiting for.
        self.apps_problem = ""  # Why chosen apps are not treated differently.
        self.since = 0.0  # When the connection began, and what went through it since.
        self.traffic = 0, 0
        self.process: rights.Connection | None = None
        self._attempt = 0
        self._fallbacks: list[Server] = []
        self._dropped = False  # Connecting again because the last connection was lost.
        # The Tor window, which has nothing to do with the connection
        self.tor: tor.TorWindow | None = None
        self._tor_number = 0
        self.tor_shown = engine.DISCONNECTED, ""
        # The server for others, which needs the computer's own connection
        self.host: Host | None = None
        self.last_host = Status()
        self.host_step = self._host_ended = ""
        self._host_timer = QTimer(self, interval=1000)
        self._host_timer.timeout.connect(self._show_host)
        self._host_state.connect(self._on_host_state)
        # Tests
        self.cancel: threading.Event | None = None  # Set while a test is running.
        self.test_number = 0
        self.testing: list[Server] = []
        self.tested: set[str] = set()
        self.attempted: set[str] = set()  # Tried since the start, even if unfinished.
        self._restart = False
        self._next: list[Server] = []  # To test as soon as the running test has ended.
        self._late = False  # Servers were listed while a test was running.
        self._moved = False  # A test learned where one of the user's own servers is.
        self.choosing = False  # Connect as soon as the best server is known.
        self._at_start = False  # Connect as soon as there are servers.
        self.loading = False
        self.started = False  # Not before the user has agreed to the first notice.
        self._closing = self._quitting = False
        self.release: updates.Release | None = None  # A newer version, if there is one.
        self.old_program = ""  # The version of OpenVPN, if it is out of date.
        # The kill switch: the firewall rule is in place, and what it lets through.
        self.blocking = False
        self._engaging = False  # It is being put in place, or already is.
        self.blocked_before = False  # Left by an earlier run, which we cannot remove.
        self._home_ip = self._server_ip = ""

        self._refresh_timer = QTimer(self, singleShot=True, interval=100)
        self._refresh_timer.timeout.connect(self.refresh)
        self._service_timer = QTimer(self, singleShot=True, interval=600)
        self._service_timer.timeout.connect(self._test_anew)
        self._usage_timer = QTimer(self, interval=1000)
        self._usage_timer.timeout.connect(self._show_usage)
        self._vpn_state.connect(self._on_vpn_state)
        self._vpn_traffic.connect(self._on_traffic)
        self._problem.connect(self.report)
        self._tor_state.connect(self._on_tor_state)
        self.vpn_log.connect(self.log_lines.append)
        # The same settings on the user's other computers; see backup.py.
        self._shared = backup.shared(storage.settings)
        self._sync_timer = QTimer(self, singleShot=True, interval=2000)
        self._sync_timer.timeout.connect(self._sync)
        storage.saved = self._sync_timer.start
        self.commands = None  # From the terminal; see commands.py.
        self.tray = tray.Tray(self)
        self.tray.opened.connect(self.bring_up)
        self.tray.connect_asked.connect(self.connect_again)
        self.tray.disconnect_asked.connect(self.disconnect_vpn)
        self.tray.quit_asked.connect(self.quit)
        self._watcher: QFileSystemWatcher | None = None
        # Windows is shutting down, or an installer wants to replace this program.
        QGuiApplication.instance().commitDataRequest.connect(self._must_quit)
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(system.asset("immersionvpn.png")))
        self.view = VIEWS[0]
        self._wide = WIDE  # The last size of the advanced view.
        self._resizing: motion.Resizing | None = None
        hints = QApplication.styleHints()
        hints.colorSchemeChanged.connect(self._system_colors_changed)
        self._build()

    # -- layout -------------------------------------------------------------

    def _build(self) -> None:
        """Create everything visible. Called again when the language changes."""
        i18n.set_language(self.storage.settings.language)
        self.view_switch = ViewSwitch((tr("Simple view"), tr("Advanced view"), tr("Host view")))
        self.view_switch.chosen.connect(lambda number: self.set_view(VIEWS[number]))
        settings = QPushButton(tr("Settings"), objectName="quiet")
        settings.clicked.connect(lambda: self.open_settings())
        more = QPushButton(tr("More") + " ▾", objectName="quiet")
        menu = QMenu(more)
        menu.addAction(tr("Import VPN profiles…"), self.import_profiles)
        menu.addSeparator()
        menu.addAction(tr("Save settings to a file…"), self.save_settings_file)
        menu.addAction(tr("Load settings from a file…"), self.load_settings_file)
        menu.addSeparator()
        menu.addAction(tr("Connection log"), lambda: LogDialog(self.log_lines, self).exec())
        menu.addAction(tr("Export shown servers…"), self._export_csv)
        menu.addAction(
            tr("Open data folder"),
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.storage.folder))),
        )
        menu.addSeparator()
        menu.addAction(tr("Report a problem…"), self.open_report)
        menu.addAction(tr("About"), self._about)
        menu.addAction(tr("Quit"), self.quit)
        more.setMenu(menu)
        header = QFrame(objectName="header")
        top = QHBoxLayout(header)
        top.setContentsMargins(14, 0, 12, 0)
        top.setSpacing(6)
        top.addWidget(self.view_switch)
        top.addStretch(1)
        self.update_button = QPushButton(objectName="strip")  # A line of its own, below.
        for button in (settings, more, self.update_button):
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # Or it stays marked after a click.
        self.update_button.clicked.connect(self.install_update)
        for widget in (settings, more):
            top.addWidget(widget)

        self.simple = SimplePage(services.shown(self.storage.settings), self.confirmed)
        self.simple.service_ticked.connect(self._service_ticked)
        self.simple.country_chosen.connect(self.choose_country)
        self.simple.accuracy_asked.connect(self.increase_accuracy)
        self.simple.profiles_changed.connect(self._account_changed)
        self.simple.services_asked.connect(lambda: self.open_settings("services"))
        self.simple.starred.connect(self._star)
        self.simple.server_chosen.connect(self.connect_to)
        self.simple.choose_for_me.connect(self.choose_for_me)
        self.simple.again.connect(self._test_again)
        self.simple.stop.connect(self.cancel_test)
        self.simple.disconnect_asked.connect(self.disconnect_vpn)
        self.simple.check_services.connect(self.check_services)
        self.advanced = AdvancedPage(self.storage, self.confirmed)
        self.advanced.connect_asked.connect(self.connect_to)
        self.advanced.connect_best.connect(self.connect_best_shown)
        self.advanced.disconnect_asked.connect(self.disconnect_vpn)
        self.advanced.test_asked.connect(self.test)
        self.advanced.test_selected.connect(lambda servers: self.test(servers, time_all=True))
        self.advanced.cancel_asked.connect(self.cancel_test)
        self.advanced.refresh_asked.connect(self.load_servers)
        self.advanced.export_profile.connect(self._export_profile)
        self.advanced.remove_profiles.connect(self.remove_profiles)
        self.advanced.check_services.connect(self.check_services)
        self.advanced.tor.asked.connect(self.toggle_tor)
        self.host_page = HostPage(self.storage.settings)
        self.host_page.start_asked.connect(self.start_hosting)
        self.host_page.stop_asked.connect(lambda: self.stop_hosting())
        self.host_page.again.connect(lambda: self.host and self.host.try_again())
        self.host_page.agreed.connect(self._agree_to_host)
        self.host_page.changed.connect(self._host_setting)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._scrolling(self.simple))
        self.pages.addWidget(self.advanced)
        self.pages.addWidget(self._scrolling(self.host_page))
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(header)
        layout.addWidget(self.update_button)
        self._show_release()  # Once it has a place, or it would be a window of its own.
        layout.addWidget(self._build_block_bar())
        layout.addWidget(self._build_program_bar())
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(central)
        self.fill()
        if not self.storage.settings.filters:  # Otherwise it remembers its own.
            self.advanced.set_country(self.storage.settings.country)
        view = self.view if self.view == "host" else VIEWS[self.storage.settings.advanced]
        self.set_view(view, save=False)
        {"simple": self.simple.country_box, "advanced": self.advanced.table, "host": self.host_page.button}[
            view
        ].setFocus()

    @staticmethod
    def _scrolling(page: QWidget) -> QScrollArea:
        """With many services added, or long texts, a small window is too low."""
        area = QScrollArea()
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidgetResizable(True)
        area.setWidget(page)
        area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return area

    def set_advanced(self, on: bool) -> None:
        self.set_view(VIEWS[on])

    def set_view(self, view: str, save: bool = True) -> None:
        """The host view is not remembered: the app starts with finding a server."""
        if view != "host":
            self.storage.settings.advanced = view == "advanced"
            if save:
                self.storage.save_settings()
        number, was_on = VIEWS.index(view), self.view == "advanced"
        self.view_switch.show_current(number)
        if self._resizing:
            self._resizing.finish()
        before = motion.Resizing.picture_of(self) if save and view != self.view else None
        self.view = view
        self.pages.setCurrentIndex(number)
        self._fit(view == "advanced", was_on, before)
        self.refresh()

    def _fit(self, on: bool, was_on: bool, before: motion.Before | None) -> None:
        """The other views have one size; the advanced one opens as large as it was before."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        room = screen.availableGeometry()
        most = QSize(room.width(), room.height() - 40)  # Below its title bar.
        if on:
            least, largest = QSize(900, 560).boundedTo(most), _ANY
            size = self._wide.boundedTo(most) if not was_on or not self.isVisible() else self.size()
        else:
            if self.isMaximized():
                self.showNormal()  # Windows shows that in its own way.
            elif was_on and self.isVisible():
                self._wide = before.window.size() if before else self.size()
            size = least = largest = SIMPLE.boundedTo(most)

        def fit() -> None:
            self.setMinimumSize(least)
            self.setMaximumSize(largest)
            self._can_maximize(on)

        place = self.geometry()
        if size == place.size() and not before or self.isMaximized():
            fit()
            return
        # From its upper left corner, unless a side of the screen is in the way.
        frame, outer = self.frameGeometry(), self.frameSize() - self.size()
        left, above = place.left(), place.top() - frame.top()
        target = QRect(
            QPoint(
                max(room.left(), min(left, room.right() - size.width())),
                max(
                    room.top() + above,
                    min(place.top(), room.bottom() + above - (size.height() + outer.height())),
                ),
            ),
            size,
        )
        if before:
            self._resizing = motion.Resizing(self, self.pages, before, target, fit)
            self._resizing.ended.connect(self._resized)
            return
        self.setMinimumSize(1, 1)
        self.setMaximumSize(_ANY)
        self.setGeometry(target) if self.isVisible() else self.resize(size)
        fit()

    def _resized(self) -> None:
        self._resizing = None

    def _can_maximize(self, on: bool) -> None:
        flag = Qt.WindowType.WindowMaximizeButtonHint
        self.overrideWindowFlags(self.windowFlags() | flag if on else self.windowFlags() & ~flag)
        if self.windowHandle():  # Already on the screen: no need to make it again.
            self.windowHandle().setFlag(flag, on)

    def _system_colors_changed(self) -> None:
        if not self.storage.settings.theme:
            dark = QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
            if dark != (theme.current is theme.DARK):
                theme.apply(QApplication.instance(), "")
                self.refresh()

    # -- showing state ------------------------------------------------------

    def refresh(self) -> None:
        """Bring both screens up to date."""
        self._refresh_timer.stop()
        self._show_block()
        self.show_old_program(self.old_program)
        self._show_tray()
        testing, active = self.cancel is not None, self.process is not None
        self.advanced.tor.setVisible(self.storage.settings.use_tor)
        self.advanced.tor.show_state(*self.tor_shown)
        self._show_advanced(testing, active)
        self._show_host()
        if active:
            self._show_connection()
        else:
            self._show_choices(testing)

    def _refresh_soon(self) -> None:
        if not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def _country_name(self, server: Server) -> str:
        return countries.name(server.country_code, server.country)

    def _show_connection(self) -> None:
        server = self.connected_server
        detail, problem = self.connection_detail()
        code = self.seen_country()
        self.simple.show_connection(
            self.state,
            countries.name(code, server.country),
            code,
            detail,
            server,
            {s.key: self.services[s.key] for s in self._wanted() if s.key in self.services},
            problem=problem,
            busy=self.is_busy(),
            can_check=self.verified and not self.checking_services,
            usage=self.usage(),
            favourite=server.key in self.storage.settings.favourites,
            seen=self._seen_by_profiles(),
        )

    def _seen_by_profiles(self) -> list[tuple[str, bool | None]]:
        """Which Netflix profiles work with the current connection."""
        return self.confirmed.seen_by("netflix", self.address.ip if self.verified and self.address else "")

    def _show_advanced(self, testing: bool, active: bool) -> None:
        detail, problem = self.connection_detail()
        server = self.connected_server
        if active:
            detail = f"{server.hostname}, {self._country_name(server)}\n{detail}".strip()
        else:
            detail = tr(self.problem) if self.problem else ""
        c = theme.current
        shade = (
            c.bad
            if problem
            else {engine.CONNECTED: c.good, engine.DISCONNECTED: c.text, engine.FAILED: c.bad}.get(
                self.state, c.warn
            )
        )
        self.advanced.show_state(
            state=self.state,
            detail=detail,
            shade=shade,
            found=self.services if active else {},
            code=self.seen_country() if active else "",
            busy=self.is_busy(),
            active=active,
            testing=testing,
            loading=self.loading,
            done=len(self.tested),
            total=max(1, len(self.testing)),
            can_check=self.verified and not self.checking_services,
            usage=self.usage(),
            seen=self._seen_by_profiles() if active else [],
        )
        self.advanced.refresh()

    def _show_choices(self, testing: bool) -> None:
        code = self.storage.settings.country
        place = countries.name(code)
        choices = self._choices() if code else []
        results = self.storage.results
        if self.choosing:
            message = tr("Finding the best server for you…")
        elif self.confirmed.checking:
            message = tr("Checking the best servers with your Netflix account…")
        elif testing and code:
            count = self._count_good()
            message = (
                tr("Testing servers in {country}… Good servers so far: {n}", country=place, n=count)
                if count
                else tr("Testing servers in {country}. This takes about 10 seconds.", country=place)
            )
        elif self.problem:
            message = tr(self.problem)
        elif not self.servers:
            message = (
                tr("Loading servers…")
                if self.loading or not self.started
                else tr("The server list could not be loaded. Check your internet connection.")
            )
        elif not code:
            message = ""  # The list above says it.
        elif not self.in_country():
            message = tr("No servers in {country} are listed right now.", country=place)
        elif choices:
            message = tr("The best servers in {country} right now:", country=place)
        elif any(s.key in self.attempted for s in self.in_country()):
            message = tr("No working server was found. Try again soon, or choose another country.")
        else:
            message = tr("Choose “Test again” to find the fastest servers.")
        self.simple.show_services(self._wanted(), code)
        self.simple.show_known(self._known(), ready=not self.choosing)
        self.simple.show_choices(
            [(server, results[server.key]) for server in choices],
            self._wanted(),
            self.storage.settings.favourites,
            message=message,
            testing=testing,
            done=len(self.tested),
            total=max(1, len(self.testing)),
            can_test=bool(code and self.in_country()),
            can_choose=bool(code and self.in_country()) and not self.choosing,
            accuracy=self._accuracy_text(),
        )

    def _accuracy_text(self) -> str:
        if services.NETFLIX not in self._wanted() or self.confirmed.account("netflix"):
            return ""
        return (
            tr("Sign in to Netflix again")
            if "netflix" in self.confirmed.accounts
            else tr("Increase test accuracy")
        )

    def _show_usage(self) -> None:
        """Once a second, so nothing else is brought up to date for it."""
        if self.isVisible() and not self.isMinimized():
            (self.advanced if self.storage.settings.advanced else self.simple).show_usage(self.usage())

    def _show_tray(self) -> None:
        connected = self.state == engine.CONNECTED and self.process is not None
        if connected != self._usage_timer.isActive():
            self._usage_timer.start() if connected else self._usage_timer.stop()
        if connected:
            text = tr(
                "Connected to {country}",
                country=countries.name(self.seen_country(), self.connected_server.country),
            )
        else:
            text = {engine.CONNECTING: tr("Connecting…"), engine.RECONNECTING: tr("Reconnecting…")}.get(
                self.state, tr("Not connected")
            )
        if self.host:
            text += "\n" + tr("You are hosting a server")
        self.tray.show_state(self.state, text)

    def _star(self, server: Server) -> None:
        stars = self.storage.settings.favourites
        stars.remove(server.key) if server.key in stars else stars.append(server.key)
        self.storage.save_settings()
        self.refresh()

    # -- the window and the icon beside the clock ---------------------------

    def say(self, title: str, text: str, warning: bool = False, only_hidden: bool = False) -> None:
        """Tell the user something: beside the clock if the window is hidden."""
        if self.isVisible() and not self.isMinimized():
            if not only_hidden:
                (QMessageBox.warning if warning else QMessageBox.information)(self, title, text)
        elif self.tray.usable:
            self.tray.say(title, text)

    def bring_up(self) -> None:
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()
        self.refresh()

    def listen_for_others(self) -> None:
        """When the app is started a second time, that copy asks this one to come up."""
        folder = self.storage.folder / "open"
        folder.mkdir(exist_ok=True)
        self._watcher = QFileSystemWatcher([str(folder)], self)
        self._watcher.directoryChanged.connect(self.bring_up)

    def stop_listening(self) -> None:
        if self.commands:
            self.commands.stop()
        if self._watcher:
            self._watcher.deleteLater()
            self._watcher = None
            shutil.rmtree(self.storage.folder / "open", ignore_errors=True)

    def _must_quit(self, _=None) -> None:
        self._quitting = True

    def quit(self) -> None:
        self._quitting = True
        self.close()

    # -- unexpected errors --------------------------------------------------

    def watch_problems(self) -> None:
        problems.watch(lambda text: self._send(self._problem, text))

    def report(self, details: str) -> None:
        if QApplication.platformName() == "offscreen" and not self.isVisible():
            return  # Started by a command, without a screen. Nobody could close it; the log has it.
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(APP_NAME)
        box.setText(tr("An unexpected error occurred."))
        box.setInformativeText(
            tr(
                "You can probably continue. If it keeps happening, please report it. The report "
                "opens on a web page, where you can review it before sending. Addresses and logins "
                "are removed."
            )
        )
        box.setDetailedText(problems.clean(details))
        send = box.addButton(tr("Report a problem…").rstrip("…"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(tr("Close"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is send:
            self.open_report(details)

    def open_report(self, details: str = "") -> None:
        QDesktopServices.openUrl(QUrl(problems.report_url(details or "", list(self.log_lines))))

    # -- Tor ----------------------------------------------------------------

    def toggle_tor(self) -> None:
        if self.tor:
            self.stop_tor()
            return
        self._tor_number += 1
        number = self._tor_number

        def report(state: str, message: str) -> None:
            try:
                self._tor_state.emit(number, state, message)
            except RuntimeError:
                pass  # The window has already closed.

        self.tor = tor.TorWindow(self.storage.folder / "tor", self.storage.settings.country, report)
        self.tor_shown = engine.CONNECTING, ""
        self.tor.start()
        self.refresh()

    def stop_tor(self) -> None:
        if self.tor:
            self.tor.stop()
            self._tor_number += 1
            self.tor, self.tor_shown = None, (engine.DISCONNECTED, "")
            self.refresh()

    def _on_tor_state(self, number: int, state: str, message: str) -> None:
        if number != self._tor_number:
            return
        self.tor_shown = state, message
        if state in (engine.DISCONNECTED, engine.FAILED):
            self.tor = None
        self.refresh()

    # -- other windows ------------------------------------------------------

    def increase_accuracy(self) -> None:
        if AccuracyDialog(self.storage, self.confirmed, self).exec():
            self._account_changed()

    def open_settings(self, page: str = "") -> None:
        settings = self.storage.settings
        before, account = copy.deepcopy(settings), self.confirmed.accounts.get("netflix")
        dialog = SettingsDialog(self.storage, self, page, self.confirmed)
        dialog.profile_menu.changed.connect(  # Opening a profile may take longer than the dialog.
            lambda: dialog.isHidden() and self._account_changed()
        )
        accepted = dialog.exec()
        if self.confirmed.accounts.get("netflix") is not account:  # Whatever was pressed last.
            self._account_changed()
        if accepted:
            self.settings_changed(before)
            if dialog.remove_driver:
                Background(lambda _: self.rights.remove_driver(), ignore, ignore)
            elif settings.split_mode and not splittunnel.installed():
                self._install_driver()
            elif (settings.split_mode, settings.split_apps) != (
                before.split_mode,
                before.split_apps,
            ) and self.process:
                self.say(APP_NAME, tr("Your choice of apps takes effect with the next connection."))
            if dialog.profile_program:  # What the user asked for in the dialog comes last.
                self.install_program(dialog.profile_program)
            elif dialog.wants_import:
                self.import_profiles()
        self.refresh()

    def settings_changed(self, before: Settings) -> None:
        """Do what new settings ask for. They are saved already; ``before`` is a copy of the old."""
        settings = self.storage.settings

        def differs(*names: str) -> bool:
            return any(getattr(settings, name) != getattr(before, name) for name in names)

        if differs("language", "theme", "extra_services", "removed_services"):
            self._rebuild()
        if not settings.use_tor:
            self.stop_tor()
        if not settings.kill_switch and self.blocking:
            self.unblock()
        if not self.storage.results:  # The user may have just told us to forget them.
            self.attempted.clear()
        if set(settings.services) - set(before.services):
            self.attempted.clear()
            self._test_anew()
        if differs("use_mirrors", "sources"):
            self._use_lists()
            self.load_servers()
        if differs("host_guests", "host_speed", "host_port"):
            self.host_page.show_choices(settings)
            self._port_is_free()
        if differs("start_with_system"):
            tray.set_start_with_system(settings.start_with_system)
        if differs("sync_folder"):
            self.start_sync()

    def _rebuild(self) -> None:
        """After a change to something that is only read when the window is made."""
        i18n.set_language(self.storage.settings.language)
        theme.apply(QApplication.instance(), self.storage.settings.theme)  # Also picks the fonts.
        self._build()

    def _install_driver(self) -> None:
        def failed(_) -> None:
            self.storage.settings.split_mode = splittunnel.OFF
            self.storage.save_settings()

        self.install("driver", tr("Installing the driver for app selection…"), ignore, failed)

    # -- taking the settings elsewhere --------------------------------------

    def save_settings_file(self) -> None:
        save_settings_file(self.storage, self)

    def load_settings_file(self) -> None:
        if load_settings_file(self.storage, self):
            self.settings_arrived()

    def settings_arrived(self) -> None:
        self._shared = backup.shared(self.storage.settings)
        self.lists[sources.OWN] = sources.own(self.storage)
        self._rebuild()
        self._use_lists()
        self.load_servers()

    def start_sync(self) -> None:
        """At the start, and when the user chooses a folder."""
        if self.storage.settings.sync_folder:
            Background(
                lambda _: backup.fetch(self.storage),
                lambda new: self.settings_arrived() if new else self._send_settings(),
                ignore,
            )

    def _sync(self) -> None:
        """A little after something was saved."""
        if backup.note_changes(self.storage, self._shared):
            self._shared = backup.shared(self.storage.settings)
            self._send_settings()

    def _send_settings(self) -> None:
        if self.storage.settings.sync_folder:
            Background(lambda _: backup.send(self.storage), ignore, ignore)

    def import_profiles(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("Import VPN profiles…").rstrip("…"), "", "OpenVPN, WireGuard (*.ovpn *.conf)"
        )
        found, unusable, locked = self.read_profiles(paths)
        if locked:
            dialog = LoginDialog(locked, self)
            accepted = dialog.exec()
            unusable += self.unlock_profiles(
                found, locked, dialog.username.text().strip() if accepted else "", dialog.password.text()
            )
        if unusable:
            QMessageBox.warning(
                self,
                APP_NAME,
                tr(
                    "These files could not be used:\n{files}\n\nA profile must be a single file that "
                    "sends all traffic through OpenVPN or WireGuard. For details, see More → "
                    "Connection log.",
                    files="\n".join(unusable[:10]),
                ),
            )
        if found:
            self.add_profiles(found)

    def read_profiles(self, paths: list[str]) -> tuple[dict[str, Profile], list[str], list[str]]:
        """Usable profiles by name; files that are none; and the names of those that need a login."""
        found: dict[str, Profile] = {}
        unusable, locked = [], []
        for path in paths:
            name = " ".join(os.path.splitext(os.path.basename(path))[0].split())[:60] or "VPN"
            try:
                with open(path, encoding="utf-8-sig", errors="replace") as file:
                    profile = Profile(text=file.read(200_000))
                config = sources.read_profile(profile)
            except (OSError, ConfigError) as error:
                self._log_line(f"{os.path.basename(path)}: {error}")
                unusable.append(os.path.basename(path))
                continue
            number, unique = 2, name
            while unique in found or unique in self.storage.profiles:
                unique, number = f"{name} ({number})", number + 1
            found[unique] = profile
            if config.needs_login and not config.username:
                locked.append(unique)
        return found, unusable, locked

    @staticmethod
    def unlock_profiles(
        found: dict[str, Profile], locked: list[str], username: str, password: str
    ) -> list[str]:
        """Give them this login. Those without one are left out; returns those it does not fit."""
        unusable = []
        for name in locked:
            found[name].username, found[name].password = username, password
            try:
                if username:
                    sources.read_profile(found[name])
                    continue
            except ConfigError:
                unusable.append(name)
            del found[name]
        return unusable

    def add_profiles(self, found: dict[str, Profile]) -> None:
        self.storage.profiles.update(found)
        self.storage.save_profiles()
        self.lists[sources.OWN] = sources.own(self.storage)
        self._use_lists()
        # Only a test shows which country a server is in.
        new = [s for s in self.lists[sources.OWN] if s.hostname in found]
        if self.cancel:
            self._next = new
            self.cancel.set()
        else:
            self.test(new)
        self.set_advanced(True)

    def remove_profiles(self, servers: list[Server]) -> None:
        names = "\n".join(server.hostname for server in servers[:10])
        if (
            QMessageBox.question(self, APP_NAME, tr("Remove these profiles?\n{names}", names=names))
            == QMessageBox.StandardButton.Yes
        ):
            self.drop_profiles(servers)

    def drop_profiles(self, servers: list[Server]) -> None:
        for server in servers:
            self.storage.profiles.pop(server.hostname, None)
            self.storage.results.pop(server.key, None)
        self.storage.save_profiles()
        self.storage.save_results()
        self.lists[sources.OWN] = sources.own(self.storage)
        self._use_lists()

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("Export shown servers…"), "servers.csv", "CSV (*.csv)")
        if path:
            try:
                self.advanced.export_csv(path)
            except OSError as error:
                QMessageBox.warning(self, tr("Save"), str(error))

    def _export_profile(self, server: Server) -> None:
        config = server.config
        # VPN Gate's keys are published for everyone; the user's own are not.
        if config.password or (server.source == sources.OWN and config.key):
            answer = QMessageBox.warning(
                self,
                tr("Save profile…").rstrip("…"),
                tr(
                    "This profile contains your password or private key. Anyone who can open the "
                    "saved file can read them and use your VPN account.\n\nSave it anyway?"
                ),
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Save:
                return
        ending = "conf" if config.proto == "wireguard" else "ovpn"
        save_text(self, f"{server.hostname}.{ending}", self.config_for(server))

    def _about(self) -> None:
        QMessageBox.about(
            self,
            tr("About"),
            (
                f"<b>{APP_NAME} {__version__}</b><p>"
                + tr(
                    "A simple way to use the free volunteer servers of the VPN Gate academic project. "
                    "Not affiliated with VPN Gate, OpenVPN or any streaming service."
                )
                + '</p><p><a href="https://www.vpngate.net/">vpngate.net</a></p>'
            ),
        )

    def show_notice(self) -> bool:
        return show_notice(self.storage, self)

    def closeEvent(self, event) -> None:
        settings = self.storage.settings
        if (
            (self.process or self.host)
            and not self._quitting
            and not self._closing
            and settings.keep_in_tray
            and self.tray.usable
        ):
            event.ignore()
            self.hide()
            if self.host:  # Each time, as nobody should share their connection unknowingly.
                self.tray.say(
                    tr("You are hosting a server"),
                    tr(
                        "Guests can still use your connection. To stop this, right-click the icon "
                        "beside the clock and choose Quit."
                    ),
                )
            elif not settings.tray_explained:
                settings.tray_explained = True
                self.storage.save_settings()
                self.tray.say(
                    tr("Still connected"),
                    tr(
                        "{app} keeps running here, beside the clock. Click the icon to open it, or "
                        "right-click it to disconnect or quit.",
                        app=APP_NAME,
                    ),
                )
            return
        if self.cancel:
            self.cancel.set()
        if self._sync_timer.isActive():  # The last change must not be lost.
            self._sync_timer.stop()
            if backup.note_changes(self.storage, self._shared) and settings.sync_folder:
                try:
                    backup.send(self.storage)
                except OSError as error:
                    log.warning("Sync: %s", error)
        process, host = self.process, self.host
        self.stop_listening()
        if self.tor:
            self.tor.stop()
        if self._closing or not process and not host and not self.walled:
            self.tray.hide()
            self.rights.close()
            event.accept()
            QApplication.exit()  # A hidden window would otherwise keep the program running.
            return
        # Finish disconnecting in the background so the window never freezes.
        self._closing = True
        unblock, self.blocking, self._engaging = self.walled, False, False
        if process and not process.started:
            self._attempt += 1  # It must not start any more.
        event.ignore()
        self.hide()

        def end(_) -> None:
            if host:  # Nobody should be sent here any more, and no door stay open.
                host.stop(wait=12)
            if process and process.started:
                process.stop(wait=12)
            if unblock:  # Closing means the user no longer wants it.
                self.rights.unblock()

        done = lambda *_: QTimer.singleShot(0, self.close)
        Background(end, done, done)
