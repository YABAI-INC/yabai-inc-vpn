"""The settings, on several pages."""

from __future__ import annotations

import os
import time
from collections.abc import Iterable
from pathlib import Path

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import backup, countries, system
from ..core.i18n import tr
from ..core.storage import LANGUAGES, Settings, Storage
from ..finding import services, sources
from ..finding.confirmed import Confirmed
from ..vpn import programs, splittunnel
from ..vpn.config import parse_dns
from . import theme
from .accuracy import AccuracyDialog, ProfileMenu, sign_out
from .dialogs import LanguagesDialog, confirm_driver, confirm_tor
from .widgets import Flow, InfoButton, Switch, color, label, rename

_OTHER = "?"  # A folder that is still to be chosen.


class SettingsDialog(QDialog):
    def __init__(self, storage: Storage, parent: QWidget, page: str = "", confirmed: Confirmed | None = None):
        """``page`` is the one to open first, such as "services"."""
        super().__init__(parent)
        self.setWindowTitle(tr("Settings"))
        self.setMinimumWidth(500)
        self._storage = storage
        self._confirmed = confirmed or Confirmed(storage)
        self._ticks = storage.settings.services  # On the main screen.
        # What the window should do once this is closed.
        self.remove_driver = self.wants_import = False
        self.profile_program: programs.Program | None = None
        self._boxes: dict[str, QCheckBox | QSpinBox] = {}
        self._pages: dict[str, list[str]] = {}  # The names of the boxes on each page.

        self.tabs = QTabWidget()
        self._build_general()
        self._build_testing()
        self._build_services()
        self._build_sources()
        self._build_connection()
        if splittunnel.supported():
            self._build_apps()
        self._build_data()
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addLayout(self._build_buttons())
        if page:
            self.tabs.setCurrentIndex(list(self._pages).index(page))
        titles = self.tabs.tabBar().sizeHint().width() + 40
        self.setMinimumWidth(max(500, titles, layout.minimumSize().width()))
        self.setMinimumHeight(500)

    # -- the parts of a page ----------------------------------------------------

    def _add(self, name: str, box: QCheckBox | QSpinBox) -> None:
        self._boxes[name] = box
        self._pages[list(self._pages)[-1]].append(name)

    def _check(self, name: str, text: str, tip: str = "", kind: type[QCheckBox] = QCheckBox) -> QCheckBox:
        box = kind(text)
        box.setChecked(getattr(self._storage.settings, name))
        box.setToolTip(tip)
        self._add(name, box)
        return box

    def _number(self, name: str, suffix: str = "", tip: str = "") -> QSpinBox:
        box = QSpinBox()
        box.setRange(*Settings.RANGES[name])
        box.setValue(getattr(self._storage.settings, name))
        box.setSuffix(suffix)
        box.setToolTip(tip)
        self._add(name, box)
        return box

    @staticmethod
    def _choice(value: str, items: Iterable[tuple[str, str]]) -> QComboBox:
        box = QComboBox()
        for text, data in items:
            box.addItem(text, data)
        box.setCurrentIndex(max(0, box.findData(value)))
        return box

    def _tab(self, key: str, title: str, scrolls: bool = False) -> QFormLayout:
        self._pages[key] = []
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(18, 18, 18, 18)
        form.setVerticalSpacing(12)
        if not scrolls:
            self.tabs.addTab(page, title)
            return form
        area = QScrollArea()
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(page)
        # So that the colour of the tab shows through.
        area.viewport().setAutoFillBackground(False)
        page.setAutoFillBackground(False)
        self.tabs.addTab(area, title)
        return form

    @staticmethod
    def _row(form: QFormLayout, text: str, field: QWidget) -> None:
        title = label(text)
        title.setMinimumHeight(field.sizeHint().height())  # So that both are on one line.
        form.addRow(title, field)

    @staticmethod
    def _source(form: QFormLayout, box: QWidget, item: sources.Source) -> None:
        """What a source is called, and a button for its website."""
        site = QPushButton(tr("Open its website"))
        site.setAccessibleName(f"{site.text()}: {item.name}")
        site.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(item.website)))
        line = QHBoxLayout()
        line.addWidget(box, 1)
        line.addWidget(site)
        form.addRow(line)
        form.addRow(label(tr(item.about), "muted", wrap=True))

    # -- the pages ----------------------------------------------------------------

    def _build_general(self) -> None:
        settings = self._storage.settings
        same = tr("Use system setting")
        self.language = self._choice(settings.language, self._languages())
        more = QPushButton(tr("Get more languages…"))
        more.clicked.connect(self._more_languages)
        language = QWidget()
        line = QHBoxLayout(language)
        line.setContentsMargins(0, 0, 0, 0)
        line.addWidget(self.language, 1)
        line.addWidget(more)
        self.theme = self._choice(settings.theme, ((same, ""), (tr("Light"), "light"), (tr("Dark"), "dark")))
        form = self._tab("general", tr("General"))
        self._row(form, tr("Language"), language)
        self._row(form, tr("Appearance"), self.theme)
        self.on_close = self._choice(
            settings.on_close,
            (
                (tr("Minimize to the tray, beside the clock"), "tray"),
                (tr("Minimize to the tray only while connected"), "connected"),
                (tr("Quit the app"), "quit"),
            ),
        )
        self.on_close.setToolTip(tr("Reopen it with the icon beside the clock"))
        self._row(form, tr("When I close the window"), self.on_close)
        form.addRow(self._check("test_on_start", tr("Test servers automatically when you choose a country")))
        form.addRow(self._check("check_after_connect", tr("Check streaming services after connecting")))
        form.addRow(self._check("check_updates", tr("Tell me when a new version is available")))
        if system.FROZEN:
            form.addRow(
                self._check(
                    "start_with_system",
                    tr("Start with Windows") if system.WINDOWS else tr("Start with the computer"),
                )
            )
        form.addRow(
            self._check(
                "connect_at_start",
                tr("Connect when the app starts"),
                tr("Connects to the last server, or to the best one if there is none"),
            )
        )

    @staticmethod
    def _languages() -> list[tuple[str, str]]:
        return [(name or tr("Use system setting"), code) for code, name in LANGUAGES.items()]

    def _more_languages(self) -> None:
        dialog = LanguagesDialog(self._storage, self)
        dialog.exec()
        chosen = dialog.added or self.language.currentData()
        self.language.clear()
        for name, code in self._languages():
            self.language.addItem(name, code)
        self.language.setCurrentIndex(max(0, self.language.findData(chosen)))

    def _build_testing(self) -> None:
        seconds = " " + tr("seconds")
        form = self._tab("testing", tr("Testing"), scrolls=True)
        form.addRow(
            self._check(
                "test_speed",
                tr("Measure real speed"),
                tr("Downloads a few megabytes through each of the best servers"),
            )
        )
        self._row(form, tr("Servers to measure (maximum)"), self._number("speed_test_count"))
        self._row(
            form,
            tr("Servers to test at once"),
            self._number("parallel_tests", tip=tr("Lower this if testing slows down your internet")),
        )
        self._row(form, tr("Time limit per server"), self._number("test_seconds", seconds))
        self._row(form, tr("Retries when a server is full"), self._number("full_retries"))
        form.addRow(label("Netflix", "cardTitle"))
        self.use_account = self._check(
            "use_account",
            tr("Check servers with your Netflix account"),
            tr("Turn this off to stop these checks. You stay signed in."),
            Switch,
        )
        self.use_account.toggled.connect(self._show_account)
        form.addRow(self.use_account)
        self.account = label(name="muted", wrap=True)
        self.account_button = QPushButton()
        self.account_button.clicked.connect(self._account_clicked)
        form.addRow(self.account)
        self.profile_menu = ProfileMenu(self._confirmed)
        self.profile_menu.changed.connect(self._show_account)
        buttons = QHBoxLayout()
        buttons.addWidget(self.profile_menu)
        buttons.addWidget(self.account_button)
        buttons.addStretch(1)
        form.addRow(buttons)
        self._row(
            form,
            tr("Servers to check with your account (maximum)"),
            self._number("account_checks", tip=tr("Per test. The daily limit is five times this number.")),
        )
        form.addRow(
            self._check(
                "first_profile_only",
                tr("Profile cycling: stop at the first profile that works"),
                tr(
                    "Turn this off to check every selected profile on each server. This sends more "
                    "requests from your account."
                ),
            )
        )
        form.addRow(
            self._check(
                "account_on_connect",
                tr("Also check with your account after connecting"),
                tr(
                    "Checks each selected profile with Netflix again every time you connect. This "
                    "sends more requests from your account."
                ),
            )
        )
        form.addRow(
            self._check(
                "share_checks",
                tr("Share the results with other users"),
                tr(
                    "Only the servers' addresses and whether they work are shared, nothing about you "
                    "or your account."
                ),
            )
        )
        self._account_rows = [
            each
            for name in ("account_checks", "first_profile_only", "account_on_connect")
            for each in (self._boxes[name], form.labelForField(self._boxes[name]))
            if each
        ]
        self._show_account()

    def _show_account(self) -> None:
        account = self._confirmed.accounts.get("netflix")
        if self._confirmed.signed("netflix"):
            text = tr("Signed in. Profile: {name}", name=", ".join(map(account.name, account.asked())))
        elif account:
            text = tr("Netflix has ended the session.")
        else:
            text = tr(
                "Netflix refuses many VPN servers only once you are signed in. The usual "
                "tests run without an account, so they cannot detect this."
            )
        self.account.setText(text)
        self.profile_menu.show_account()
        self.profile_menu.setVisible(bool(self._confirmed.signed("netflix")))
        self.account_button.setText(
            tr("Sign out")
            if self._confirmed.signed("netflix")
            else tr("Sign in to Netflix again")
            if account
            else tr("Increase test accuracy")
        )
        on = self.use_account.isChecked()
        for each in (self.account, self.profile_menu, *self._account_rows):
            each.setEnabled(on)
        # Signing out is always possible.
        self.account_button.setEnabled(on or bool(self._confirmed.signed("netflix")))

    def _account_clicked(self) -> None:
        if self._confirmed.signed("netflix"):
            sign_out(self._confirmed)
        elif AccuracyDialog(self._storage, self._confirmed, self).exec():
            for name in ("account_checks", "share_checks"):  # They were asked for there, too.
                box, value = self._boxes[name], getattr(self._storage.settings, name)
                box.setChecked(value) if isinstance(box, QCheckBox) else box.setValue(value)
        self._show_account()

    def _build_services(self) -> None:
        settings = self._storage.settings
        form = self._tab("services", tr("Streaming services"), scrolls=True)
        form.addRow(
            label(tr("Services to show on the main screen and as columns in the advanced view:"), wrap=True)
        )
        self.services: dict[str, QCheckBox] = {}
        self._groups: list[tuple[QPushButton, str, list[str]]] = []
        shown = {service.key for service in services.shown(settings)}
        groups = sorted(
            services.by_country(), key=lambda group: (len(group[0]) > 1, countries.name(min(group[0])))
        )
        for title, offered in (
            (tr("In many countries"), list(services.MAJOR)),
            *(
                (
                    sorted(countries.name(code) for code in places)[0]
                    if len(places) == 1
                    else tr("Several countries"),
                    offered,
                )
                for places, offered in groups
            ),
        ):
            grid = QGridLayout()
            grid.setHorizontalSpacing(20)
            grid.setVerticalSpacing(12)
            for place, service in enumerate(offered):
                self.services[service.key] = box = QCheckBox(service.name)
                box.setChecked(service.key in shown)
                if len(service.countries) > 1:
                    box.setToolTip(", ".join(sorted(map(countries.name, service.countries))))
                grid.addWidget(box, place // 3, place % 3)
            for column in range(3):
                grid.setColumnMinimumWidth(column, 100)
            grid.setColumnStretch(3, 1)
            form.addRow(self._group_title(title, [service.key for service in offered]), grid)
        self._show_groups()
        form.addRow(
            self._check("test_local", tr("In the advanced view, test all services of the server's country"))
        )

    def _build_sources(self) -> None:
        settings = self._storage.settings
        form = self._tab("sources", tr("Server sources"), scrolls=True)

        form.addRow(self._check("use_mirrors", tr("Find more VPN Gate servers through its mirror sites")))
        self.sources: dict[str, QCheckBox] = {}
        for item in sources.optional():
            self.sources[item.key] = box = QCheckBox(item.name)
            box.setChecked(item.key in settings.sources)
            self._source(form, box, item)
        self.tor = self._check("use_tor", sources.TOR.name)
        self.tor.clicked.connect(self._tor_clicked)
        line = QWidget()
        inside = QHBoxLayout(line)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.addWidget(self.tor)
        warning = label(tr("Only for browsing"))
        color(warning, theme.current.bad)
        inside.addWidget(warning, 1)
        self._source(form, line, sources.TOR)
        form.addRow(label(tr("My profiles"), "cardTitle"))
        form.addRow(
            label(
                tr(
                    "Have an account with a VPN service? Get an OpenVPN or WireGuard file from its "
                    "website and import it here. These services offer one with a free account:"
                ),
                "muted",
                wrap=True,
            )
        )
        for item in sources.WITH_ACCOUNT:
            self._source(form, label(item.name), item)
        bring = QPushButton(tr("Import VPN profiles…"))
        bring.clicked.connect(self._import)
        form.addRow(bring)
        if programs.installable() and not programs.find(programs.WIREGUARD):
            wire = QPushButton(tr("Install WireGuard (needed for most of these)"))
            wire.clicked.connect(self._install_wireguard)
            form.addRow(wire)

    def _build_connection(self) -> None:
        settings = self._storage.settings
        self.dns = QLineEdit(settings.dns)
        self.dns.setPlaceholderText("8.8.8.8, 1.1.1.1")
        self.dns.setToolTip(
            tr(
                "They translate website names into addresses, inside the VPN. Some also block ads, "
                "such as AdGuard's: 94.140.14.14, 94.140.15.15"
            )
        )
        seconds = " " + tr("seconds")
        form = self._tab("connection", tr("Connection"))
        form.addRow(
            self._check(
                "leak_protection",
                tr("Prevent location leaks (recommended)"),
                tr(
                    "Blocks IPv6 and outside DNS while connected, because either can show websites "
                    "your real location. Turn off only if connections do not work."
                ),
            )
        )
        form.addRow(
            self._check(
                "reconnect",
                tr("If a connection is lost, try the next best server"),
                tr("Until then, your normal connection is used, unless the kill switch is on"),
            )
        )
        form.addRow(
            self._check("kill_switch", tr("Kill switch: block the internet if the VPN connection drops"))
        )
        form.addRow(
            label(
                tr(
                    "No traffic then leaves outside the VPN until you reconnect or unblock the internet. "
                    "Your home network stays reachable."
                ),
                "muted",
                wrap=True,
            )
        )
        self._row(form, tr("Servers to try with “Choose for me”"), self._number("fallback_attempts"))
        self._row(form, tr("Connection timeout"), self._number("connect_seconds", seconds))
        self._row(form, tr("DNS servers"), self.dns)

    def _build_data(self) -> None:
        settings = self._storage.settings
        form = self._tab("data", tr("Data"))
        form.addRow(label(tr("Sync settings across devices"), "cardTitle"))
        form.addRow(
            label(
                tr(
                    "Choose a folder that OneDrive, Google Drive, Dropbox or iCloud Drive syncs between "
                    "your devices. The app syncs your settings and favourites through it. This uses your "
                    "own account with that service; the app itself has no accounts."
                ),
                "muted",
                wrap=True,
            )
        )
        folders = [(name, path) for name, path in backup.cloud_folders()]
        if settings.sync_folder and settings.sync_folder not in [path for _, path in folders]:
            folders.append((settings.sync_folder, settings.sync_folder))
        self.sync = self._choice(
            settings.sync_folder,
            ((tr("Only on this computer"), ""), *folders, (tr("Another folder…"), _OTHER)),
        )
        self.sync.activated.connect(self._sync_chosen)
        self.sync_password = QLineEdit(backup.load_password(self._storage))
        self.sync_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.sync_password.setPlaceholderText(tr("Leave empty to exclude profiles"))
        self.sync_password.setToolTip(
            tr(
                "Your VPN profiles contain keys and passwords, so they are only synced if you set a "
                "password here to encrypt them. Use the same password on each computer."
            )
        )
        self._row(form, tr("Folder"), self.sync)
        self._row(form, tr("Password for VPN profiles"), self.sync_password)
        form.addRow(label(tr("To do this manually, use More → Save settings to a file."), "muted", wrap=True))
        form.addRow(label(tr("On this computer"), "cardTitle"))
        self.clear_results = QPushButton(tr("Clear all test results"))
        self.clear_results.clicked.connect(self._clear_results)
        self.clear_hidden = QPushButton(tr("Show hidden servers again ({n})", n=len(settings.hidden)))
        self.clear_hidden.setEnabled(bool(settings.hidden))
        self.clear_hidden.clicked.connect(self._clear_hidden)
        form.addRow(self.clear_results)
        form.addRow(self.clear_hidden)
        form.addRow(label(tr("Data folder: {folder}", folder=str(self._storage.folder)), "muted", wrap=True))

    def _build_buttons(self) -> QHBoxLayout:
        buttons = QDialogButtonBox()
        save = buttons.addButton(tr("Save"), QDialogButtonBox.ButtonRole.AcceptRole)
        rename(save, "primary")
        buttons.addButton(tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        defaults = QPushButton(tr("Restore defaults"))
        defaults.setToolTip(tr("Only for this page"))
        defaults.clicked.connect(lambda: self._defaults([list(self._pages)[self.tabs.currentIndex()]]))
        more = QPushButton("▾", objectName="menu")
        more.setAccessibleName(tr("Restore the defaults of all pages"))
        menu = QMenu(more)
        menu.addAction(tr("Restore the defaults of all pages"), lambda: self._defaults(list(self._pages)))
        more.setMenu(menu)
        pair = QHBoxLayout()  # They belong together.
        pair.setSpacing(1)
        pair.addWidget(defaults)
        pair.addWidget(more)
        pair.addStretch(1)
        pair.addWidget(buttons)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        return pair

    def _group_title(self, title: str, keys: list[str]) -> QWidget:
        """A country's name, and a button that ticks or unticks all its services."""
        part = QWidget()
        column = QVBoxLayout(part)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        column.addWidget(label(title, "muted"))
        if len(keys) > 1:
            button = QPushButton(objectName="small")
            button.clicked.connect(lambda: self._tick_group(keys))
            self._groups.append((button, title, keys))
            for key in keys:
                self.services[key].toggled.connect(self._show_groups)
            column.addWidget(button, alignment=Qt.AlignmentFlag.AlignLeft)
        column.addStretch(1)
        return part

    def _tick_group(self, keys: list[str]) -> None:
        on = not all(self.services[key].isChecked() for key in keys)
        for key in keys:
            self.services[key].setChecked(on)

    def _show_groups(self, *_) -> None:
        for button, title, keys in self._groups:
            button.setText(
                tr("Deselect all")
                if all(self.services[key].isChecked() for key in keys)
                else tr("Select all")
            )
            button.setAccessibleName(f"{title}: {button.text()}")

    def _build_apps(self) -> None:
        """Which programs use the VPN. For those who look for it; at first, all of them do."""
        settings = self._storage.settings
        form = self._tab("apps", tr("Apps"))
        head = QHBoxLayout()
        head.addWidget(label(tr("Choose which apps use the VPN"), "cardTitle"))
        head.addSpacing(8)
        head.addWidget(
            InfoButton(
                tr(
                    "Normally, all traffic on this computer goes through the VPN. Here you can exclude "
                    "some apps, or let only some use it. While you are connected, a driver identifies "
                    "which app opens a connection and routes it accordingly. Apps started by a selected "
                    "app are treated the same way. Changes take effect with the next connection."
                )
            )
        )
        head.addStretch(1)
        form.addRow(head)
        self.split = self._choice(
            settings.split_mode,
            (
                (tr("All apps"), splittunnel.OFF),
                (tr("All except the ones below"), splittunnel.SKIP),
                (tr("Only the ones below"), splittunnel.ONLY),
            ),
        )
        self.split.setAccessibleName(tr("Choose which apps use the VPN"))
        self.split.activated.connect(self._split_chosen)
        form.addRow(self.split)
        self.apps = QListWidget()
        self.apps.setAccessibleName(tr("Chosen apps"))
        self.apps.setMinimumHeight(130)
        for path in settings.split_apps:
            self._add_app(path)
        form.addRow(self.apps)
        add = QPushButton(tr("Add a running app") + " ▾")
        menu = QMenu(add)
        menu.aboutToShow.connect(lambda: self._fill_running(menu))
        add.setMenu(menu)
        browse = QPushButton(tr("Choose a program file…"))
        browse.clicked.connect(self._browse_app)
        remove = QPushButton(tr("Remove"))
        remove.clicked.connect(
            lambda: [self.apps.takeItem(self.apps.row(item)) for item in self.apps.selectedItems()]
        )
        line = Flow()
        for button in (add, browse, remove):
            line.addWidget(button)
        form.addRow(line)
        self._app_parts = (self.apps, add, browse, remove)
        self.split_note = label(name="muted", wrap=True)
        form.addRow(self.split_note)
        if splittunnel.installed():
            self.driver_button = QPushButton(tr("Remove the driver"), objectName="quiet")
            self.driver_button.clicked.connect(self._remove_driver)
            form.addRow(self.driver_button)
        self._show_split()

    def _show_split(self) -> None:
        mode = self.split.currentData()
        for widget in self._app_parts:
            widget.setEnabled(mode != splittunnel.OFF)
        self.split_note.setText(
            {
                splittunnel.OFF: tr("All traffic on this computer goes through the VPN while connected."),
                splittunnel.SKIP: tr(
                    "Useful for banking apps or games that block VPNs. These apps keep your normal address."
                ),
                splittunnel.ONLY: tr(
                    "Useful if you watch in one browser and want to leave everything else as it is. "
                    "Add that browser. All other apps keep your normal address."
                ),
            }[mode]
        )

    def _split_chosen(self) -> None:
        if self.split.currentData() and not splittunnel.installed() and not confirm_driver(self):
            self.split.setCurrentIndex(0)
        self.remove_driver = False
        self._show_split()

    def _add_app(self, path: str) -> None:
        if path and not self.apps.findItems(path, Qt.MatchFlag.MatchFixedString):
            self.apps.addItem(path)

    def _fill_running(self, menu: QMenu) -> None:
        menu.clear()
        for path in splittunnel.own_apps():
            action = menu.addAction(Path(path).stem.replace("&", "&&"), lambda path=path: self._add_app(path))
            action.setToolTip(path)
        menu.setToolTipsVisible(True)

    def _browse_app(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("Choose a program file…").rstrip("…"), "", "(*.exe)")
        self._add_app(os.path.normpath(path) if path else "")

    def _remove_driver(self) -> None:
        self.remove_driver = True
        self.split.setCurrentIndex(0)
        self.driver_button.setEnabled(False)
        self._show_split()

    def _import(self) -> None:
        self.wants_import = True
        self._save()

    def _install_wireguard(self) -> None:
        self.profile_program = programs.WIREGUARD
        self._save()

    def _sync_chosen(self) -> None:
        if self.sync.currentData() != _OTHER:
            return
        path = QFileDialog.getExistingDirectory(self, tr("Another folder…").rstrip("…"))
        if path:
            path = os.path.normpath(path)
            self.sync.insertItem(self.sync.count() - 1, path, path)
        self.sync.setCurrentIndex(max(0, self.sync.findData(path)))

    def _tor_clicked(self, on: bool) -> None:
        if on and not confirm_tor(self):
            self.tor.setChecked(False)

    def _clear_results(self) -> None:
        self._storage.results.clear()
        self._storage.save_results()
        self._confirmed.forget()
        self.clear_results.setEnabled(False)

    def _clear_hidden(self) -> None:
        self._storage.settings.hidden.clear()
        self._storage.save_settings()
        self.clear_hidden.setEnabled(False)

    def _defaults(self, pages: list[str]) -> None:
        fresh = Settings()
        for page in pages:
            for name in self._pages[page]:
                box, value = self._boxes[name], getattr(fresh, name)
                box.setChecked(value) if isinstance(box, QCheckBox) else box.setValue(value)
        if "general" in pages:
            self.language.setCurrentIndex(0)
            self.theme.setCurrentIndex(0)
        if "services" in pages:
            shown = {service.key for service in services.shown(fresh)}
            for key, box in self.services.items():
                box.setChecked(key in shown)
            self._ticks = fresh.services
        if "sources" in pages:
            for key, box in self.sources.items():
                box.setChecked(key in fresh.sources)
        if "connection" in pages:
            self.dns.clear()
        if "apps" in pages:
            self.split.setCurrentIndex(0)
            self._show_split()
        if "data" in pages:
            self.sync.setCurrentIndex(0)
            self.sync_password.clear()

    def _save(self) -> None:
        try:
            dns = parse_dns(self.dns.text())
        except ValueError:
            QMessageBox.warning(
                self, tr("Settings"), tr("DNS servers must be one or two addresses such as 8.8.8.8.")
            )
            return
        settings = self._storage.settings
        if splittunnel.supported():
            apps = [self.apps.item(n).text() for n in range(self.apps.count())]
            if self.split.currentData() and not apps:
                QMessageBox.warning(
                    self, tr("Settings"), tr("Add at least one app, or let all apps use the VPN.")
                )
                return
            settings.split_mode, settings.split_apps = self.split.currentData(), apps
        folder = self.sync.currentData()
        if folder and folder != settings.sync_folder:
            self._ask_which_settings(folder)
        settings.sync_folder = folder
        backup.save_password(self._storage, self.sync_password.text() if folder else "")
        for name, box in self._boxes.items():
            setattr(settings, name, box.isChecked() if isinstance(box, QCheckBox) else box.value())
        settings.sources = [key for key, box in self.sources.items() if box.isChecked()]
        before = {service.key for service in services.shown(settings)}
        chosen = [key for key, box in self.services.items() if box.isChecked()]
        services.offer(settings, chosen)
        # A service that was just added is ticked on the main screen, if it is offered in
        # the chosen country; a removed one is not.
        settings.services = [
            *(key for key in self._ticks if key in chosen),
            *(
                key
                for key in chosen
                if key not in before
                and key not in self._ticks
                and (not settings.country or services.offered_in(services.ALL[key], settings.country))
            ),
        ]
        settings.language, settings.theme = self.language.currentData(), self.theme.currentData()
        settings.on_close = self.on_close.currentData()
        settings.dns = ", ".join(dns)
        self._storage.save_settings()
        self.accept()

    def _ask_which_settings(self, folder: str) -> None:
        """A folder may already hold the settings of another computer."""
        settings = self._storage.settings
        if not (Path(folder) / backup.NAME).is_file():
            settings.changed = settings.changed or 1
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("Settings"))
        box.setText(tr("This folder already has settings from another computer."))
        theirs = box.addButton(tr("Use those settings"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Replace with my settings"), QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(theirs)
        box.exec()
        settings.changed = 0 if box.clickedButton() is theirs else time.time()
