"""The advanced screen: every server, every measurement, and full control."""

from __future__ import annotations

import csv
from dataclasses import replace

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QFont, QFontMetrics, QGuiApplication, QKeySequence
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..core import countries
from ..core.i18n import N_, tr
from ..core.storage import Storage
from ..finding import services, sources
from ..finding.filters import UNTESTED, UNUSABLE, Filters
from ..finding.netflix import FULL
from ..finding.servers import Server
from ..finding.confirmed import Confirmed
from ..finding.tester import verdict
from ..vpn import engine
from .columns import COLUMNS, INDEX, STATUS_NAMES, cell_text, local_results, source_name
from .table import FrozenTable, ServerModel
from .widgets import (
    FLAG,
    VERDICT_NAMES,
    CheckMenu,
    Flow,
    Spinner,
    StepBox,
    TorPanel,
    Verdicts,
    color,
    label,
    mark,
)

# What the arrows of the filters can stop at. How far one press goes depends on the servers.
_STEPS = {
    "min_speed": (1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 60, 80, 100, 150, 200, 300, 500),
    "max_ping": (10, *range(20, 200, 10), *range(200, 400, 20), 400, 450, 500, 600, 800, 1000),
    "max_users": (1, 2, 5, *range(10, 100, 5), *range(100, 200, 10), 200, 250, 300, 400, 500, 1000),
    "min_uptime": (
        1,
        2,
        3,
        6,
        9,
        12,
        18,
        24,
        36,
        *(24 * days for days in (2, 3, 4, 5, 6, 7, 10, 14, 21, 30, 45, 60, 75, 90, 120, 180, 365)),
    ),
    "min_record": tuple(range(10, 101, 10)),
}
# At least this wide, and wider where a longer language needs it.
_WIDTHS = {
    "star": 34,
    "country": 112,
    "name": 112,
    "status": 78,
    "ping": 72,
    "speed": 92,
    **dict.fromkeys(services.ALL, 104),
    "local": 104,
    "users": 62,
    "protocol": 88,
    "exit": 160,
    "record": 92,
    "claimed": 104,
    "uptime": 76,
    "operator": 200,
    "source": 96,
    "tested": 76,
}


class AdvancedPage(QWidget):
    connect_asked = pyqtSignal(object)
    connect_best = pyqtSignal()
    disconnect_asked = pyqtSignal()
    test_asked = pyqtSignal(object)  # The servers to test.
    test_selected = pyqtSignal(object)  # The same, and the user wants to know every speed.
    cancel_asked = pyqtSignal()
    refresh_asked = pyqtSignal()
    export_profile = pyqtSignal(object)
    remove_profiles = pyqtSignal(list)
    check_services = pyqtSignal()

    def __init__(self, storage: Storage, confirmed: Confirmed):
        super().__init__()
        self.storage, self._confirmed = storage, confirmed
        self.servers: list[Server] = []
        self._tested = ""  # How far a test is.
        self._testing = self._active = self._loading = False
        self._build()

    def _build(self) -> None:
        self.filters = Filters.load(self.storage.settings.filters)
        left = QVBoxLayout()
        left.addLayout(self._build_filters())
        self._build_more_filters()
        left.addWidget(self.more)
        self._build_table()
        left.addWidget(self.table, 1)
        self.empty = label(name="muted", center=True, wrap=True)
        left.addWidget(self.empty, 1)
        actions = self._build_actions()
        left.addWidget(self.progress)
        left.addLayout(actions)
        left.setContentsMargins(0, 0, 0, 0)
        main = QWidget()
        main.setLayout(left)
        main.setMinimumWidth(480)
        side = self._build_side()
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(14)  # The whole gap can be grabbed.
        self.split.addWidget(main)
        self.split.addWidget(side)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 0)
        self.split.setSizes([10_000, max(self.storage.settings.side_width, side.minimumWidth())])
        self.split.splitterMoved.connect(self._side_resized)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.addWidget(self.split)
        self._build_keys()

    def _build_filters(self) -> Flow:
        """The line above the table."""
        self.country_menu = CheckMenu(tr("Countries"))
        self.service_menu = CheckMenu(tr("Services"))
        self.service_menu.fill(
            [
                ("", [(s.key, s.name) for s in services.MAJOR]),
                *sorted(
                    (
                        (
                            countries.name(min(places)) if len(places) == 1 else tr("Several countries"),
                            [(s.key, s.name) for s in group],
                        )
                        for places, group in services.by_country()
                        if len(places) == 1
                    ),
                    key=lambda item: item[0],
                ),
                *(
                    (tr("Several countries"), [(s.key, s.name) for s in group])
                    for places, group in services.by_country()
                    if len(places) > 1
                ),
            ]
        )
        # No server works with every service there is.
        self.service_menu.all_ticked.connect(lambda: self.match_box.setCurrentIndex(1))
        self.match_box = QComboBox()
        self.match_box.addItem(tr("All of them"), False)
        self.match_box.addItem(tr("At least one"), True)
        self.match_box.setToolTip(
            tr("Whether a server must work with all selected services or with at least one")
        )
        self.match_box.setAccessibleName(self.match_box.toolTip())
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText(tr("Search"))
        self.search_box.setToolTip(
            tr(
                "Search by name, address, operator or port. All words must match. Put - before a "
                "word to exclude it."
            )
        )
        self.search_box.setMinimumWidth(110)
        self.search_box.setClearButtonEnabled(True)
        self.more_button = QPushButton(objectName="filter")
        self.more_button.setCheckable(True)
        self.more_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.clear_button = QPushButton(tr("Reset filters"), objectName="quiet")
        self.clear_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.clear_button.clicked.connect(self.clear_filters)
        top = Flow()
        for widget in (
            self.country_menu,
            self.service_menu,
            self.match_box,
            self.search_box,
            self.more_button,
            self.clear_button,
        ):
            top.addWidget(widget)
        return top

    def _build_more_filters(self) -> None:
        self.status_menu = CheckMenu(tr("Status"))
        self.status_menu.fill(
            [("", [(key, tr(name)) for key, name in (*STATUS_NAMES.items(), (UNTESTED, N_("Not tested")))])]
        )
        self.source_menu = CheckMenu(tr("Source"))
        self.source_menu.fill(
            [
                (
                    "",
                    [
                        (key, source_name(key))
                        for key in sources.NAMES
                        if key != sources.COMMUNITY.key or sources.COMMUNITY in sources.optional()
                    ],
                )
            ]
        )
        self.protocol_box = QComboBox()
        for text, value in ((tr("Any"), ""), ("TCP", "tcp"), ("UDP", "udp"), ("WireGuard", "wireguard")):
            self.protocol_box.addItem(text, value)
        self.protocol_box.setAccessibleName(tr("Protocol"))
        self.numbers: dict[str, StepBox] = {}
        for name, unit, about in (
            ("min_speed", " Mbps", tr("Servers without a measured speed are hidden.")),
            ("max_ping", " ms", tr("Servers that have not answered yet are hidden.")),
            ("max_users", "", ""),
            ("min_uptime", " h", ""),
            (
                "min_record",
                " %",
                tr(
                    "Percentage of your earlier tests in which the server worked. Servers that were "
                    "never tested are hidden."
                ),
            ),
        ):
            self.numbers[name] = box = StepBox(
                _STEPS[name], name.startswith("max"), lambda n=name: self._values(n)
            )
            box.setRange(0, Filters.LIMITS[name])
            box.setSuffix(unit)
            box.setToolTip(about)
            box.setSpecialValueText(tr("Any"))
            box.valueChanged.connect(self._filters_changed)
        widest = max(box.sizeHint().width() for box in self.numbers.values())
        for box in self.numbers.values():
            box.setFixedWidth(max(92, widest))
        self.offline_box = QCheckBox(tr("Hide unusable"))
        self.offline_box.setToolTip(tr("Hide servers that are offline or passed no traffic"))
        self.star_box = QCheckBox(tr("Favourites"))
        self.same_box = QCheckBox(tr("Listed country confirmed"))
        self.same_box.setToolTip(tr("Websites see an address in the country listed for the server"))
        self.more = QFrame(objectName="card")
        grid = Flow(18, columns=True)
        for text, box in (
            (tr("Speed, at least"), self.numbers["min_speed"]),
            (tr("Ping, at most"), self.numbers["max_ping"]),
            (tr("Users, at most"), self.numbers["max_users"]),
            (tr("Uptime, at least"), self.numbers["min_uptime"]),
            (tr("Tests passed, at least"), self.numbers["min_record"]),
            (tr("Protocol"), self.protocol_box),
        ):
            box.setAccessibleName(text)
            pair = QWidget()
            line = QHBoxLayout(pair)
            line.setContentsMargins(0, 0, 0, 0)
            line.addWidget(label(text, "muted"), 1)
            line.addWidget(box)
            grid.addWidget(pair)
        last = Flow(16)
        for widget in (self.status_menu, self.source_menu, self.offline_box, self.star_box, self.same_box):
            last.addWidget(widget)
        inside = QVBoxLayout(self.more)
        inside.setContentsMargins(12, 10, 12, 10)
        inside.setSpacing(10)
        inside.addLayout(grid)
        inside.addLayout(last)
        self._show_filters()
        self.more.setVisible(self.filters.count_more() > 0)
        self.more_button.setChecked(self.filters.count_more() > 0)
        self.more_button.toggled.connect(self.more.setVisible)
        self.more_button.toggled.connect(lambda *_: self._show_filters())
        for menu in (self.country_menu, self.service_menu, self.status_menu, self.source_menu):
            menu.changed.connect(self._filters_changed)
        for box in (self.match_box, self.protocol_box):
            box.currentIndexChanged.connect(self._filters_changed)
        for box in (self.offline_box, self.star_box, self.same_box):
            box.toggled.connect(self._filters_changed)
        self.search_box.textChanged.connect(self.refresh)

    def _build_table(self) -> None:
        self.model = ServerModel(self.storage, self._confirmed)
        self.table = FrozenTable()
        self.table.setModel(self.model)
        self.table.setFont(QGuiApplication.font())  # Windows would use another for tables.
        frozen = self.table.frozen
        for view in (self.table, frozen):
            view.horizontalHeader().setHighlightSections(False)
            view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            view.setAlternatingRowColors(True)
            view.setShowGrid(False)
            view.setWordWrap(False)
            view.verticalHeader().hide()
            view.verticalHeader().setDefaultSectionSize(30)
            view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            view.doubleClicked.connect(lambda *_: self._connect_selected())
        self.table.customContextMenuRequested.connect(self._menu)
        frozen.customContextMenuRequested.connect(
            lambda position: self._menu(frozen.viewport().mapTo(self.table.viewport(), position))
        )
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._selection_changed())
        header = self.table.horizontalHeader()
        header.setSectionsMovable(True)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        header.setSortIndicator(self.model.column, Qt.SortOrder.AscendingOrder)
        header.sortIndicatorChanged.connect(self._sort)
        header.setMinimumSectionSize(34)
        header.setStretchLastSection(True)  # No empty strip beside the columns.
        for view in (self.table, frozen):
            view.setIconSize(FLAG)
        self._usual = {key: max(width, self._needed(key)) for key, width in _WIDTHS.items()}
        self._widths_timer = QTimer(self, singleShot=True, interval=600)
        self._widths_timer.timeout.connect(self.storage.save_settings)
        self._sizing = False
        self._size_columns()
        header.sectionResized.connect(self._column_resized)
        for heading in (header, frozen.horizontalHeader()):
            heading.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            heading.customContextMenuRequested.connect(
                lambda position, h=heading: self._column_menu(h.mapToGlobal(position))
            )
        frozen.horizontalHeader().setSectionsClickable(True)
        frozen.horizontalHeader().setSortIndicatorShown(True)
        frozen.horizontalHeader().setSortIndicator(self.model.column, Qt.SortOrder.AscendingOrder)
        frozen.horizontalHeader().setMinimumSectionSize(34)
        self._shown = {service.key for service in services.shown(self.storage.settings)}
        for number, column in enumerate(COLUMNS):
            self.table.setColumnHidden(
                number, not self._offered(column.key) or column.key in self.storage.settings.hidden_columns
            )

    def _build_actions(self) -> Flow:
        """The line below the table."""
        self.refresh_button = QPushButton(tr("Update list"))
        self.refresh_button.clicked.connect(self.refresh_asked)
        self.test_button = QPushButton(tr("Test shown servers"))
        self.test_button.clicked.connect(lambda: self.test_asked.emit(list(self._to_test())))
        self.test_selected_button = QPushButton(tr("Test selected"))
        self.test_selected_button.clicked.connect(lambda: self.test_selected.emit(self.selected()))
        self.cancel_button = QPushButton(tr("Stop test"))
        self.cancel_button.clicked.connect(self.cancel_asked)
        self.count = label(name="muted")
        self.unusable_button = QPushButton(objectName="quiet")
        self.unusable_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.unusable_button.clicked.connect(self.offline_box.toggle)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        # On a line of its own, which is kept free, so nothing moves when a test begins.
        policy = self.progress.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.progress.setSizePolicy(policy)
        self.count.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.count.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        actions = Flow()
        for widget in (
            self.refresh_button,
            self.test_button,
            self.test_selected_button,
            self.cancel_button,
            self.count,
            self.unusable_button,
        ):
            actions.addWidget(widget)
        return actions

    def _build_keys(self) -> None:
        for keys, action in (
            (QKeySequence(Qt.Key.Key_Return), self._connect_selected),
            (QKeySequence("F5"), self.refresh_button.click),
            (QKeySequence("Ctrl+T"), self.test_button.click),
            (QKeySequence("Ctrl+F"), self.search_box.setFocus),
            (QKeySequence("Ctrl+D"), self._toggle_favourite),
        ):
            shortcut = QAction(self)
            shortcut.setShortcut(keys)
            shortcut.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.triggered.connect(action)
            # Return must still work normally inside the search box.
            (self.table if keys == QKeySequence(Qt.Key.Key_Return) else self).addAction(shortcut)

    def _offered(self, key: str) -> bool:
        """Whether a column may be shown: one for a service only if the settings offer it."""
        return key not in services.ALL or key in self._shown

    def _needed(self, key: str) -> int:
        """How wide a column must be for its title and its usual texts in this language."""
        title = QFont(self.table.font())
        title.setBold(True)
        column = COLUMNS[INDEX[key]]
        needed = QFontMetrics(title).horizontalAdvance(tr(column.title)) + 18
        texts = (
            [tr(name) for name in STATUS_NAMES.values()]
            if key == "status"
            else [tr(VERDICT_NAMES[status]) for status in (FULL, services.COUNTRY, services.UNSURE)]
            if key in services.ALL
            else []
        )
        metrics = self.table.fontMetrics()
        # The status column is sorted at first, so its title also has an arrow.
        return max(
            [
                needed + (18 if key == "status" else 0),
                *(metrics.horizontalAdvance(text) + 26 for text in texts),
            ]
        )

    def _size_columns(self) -> None:
        """As wide as the user made them, or else as their texts need."""
        metrics, wide = self.table.fontMetrics(), dict(self._usual)
        for key, room in (("country", 26 + FLAG.width()), ("name", 26), ("protocol", 26)):
            texts = {cell_text(key, server, None, False) for server in self.servers}
            wide[key] = min(
                240, max([wide[key], *(metrics.horizontalAdvance(text) + room for text in texts)])
            )
        self._sizing = True
        for key, width in {**wide, **self.storage.settings.column_widths}.items():
            if key in INDEX and not self.table.isColumnHidden(INDEX[key]):
                self.table.setColumnWidth(INDEX[key], width)
        self._sizing = False

    def _column_resized(self, column: int, before: int, now: int) -> None:
        header = self.table.horizontalHeader()
        last = max(
            (header.visualIndex(n) for n in range(len(COLUMNS)) if not self.table.isColumnHidden(n)),
            default=-1,
        )
        if self._sizing or not before or not now or header.visualIndex(column) == last:
            return  # Not the user: shown, hidden, or stretched to the edge.
        self.storage.settings.column_widths[COLUMNS[column].key] = now
        self._widths_timer.start()  # Not for every step of the mouse.

    def _side_resized(self, *_) -> None:
        self.storage.settings.side_width = self.split.sizes()[1]
        self._widths_timer.start()

    def _usual_widths(self) -> None:
        settings = self.storage.settings
        settings.column_widths, settings.side_width = {}, 0
        self._size_columns()
        self.split.setSizes([10_000, self.split.widget(1).minimumWidth()])
        self.storage.save_settings()

    def _build_side(self) -> QWidget:
        side = QWidget()
        layout = QVBoxLayout(side)
        layout.setContentsMargins(16, 16, 16, 16)
        self.status = label(name="cardTitle", wrap=True)
        self.spinner = Spinner(20)
        head = QHBoxLayout()
        head.addWidget(self.status, 1)
        head.addWidget(self.spinner)
        layout.addLayout(head)
        self.status_detail = label(name="muted", wrap=True)
        self.usage = label(name="muted", wrap=True)
        self.usage.setToolTip(tr("Time and data since connecting"))
        self.services = Verdicts(table=True)
        self.best_button = QPushButton(tr("Choose for me"))
        self.best_button.setToolTip(tr("Uses the best server among those shown"))
        self.best_button.clicked.connect(self.connect_best)
        self.connect_button = QPushButton(tr("Connect to selected"), objectName="primary")
        self.connect_button.clicked.connect(self._connect_selected)
        self.disconnect_button = QPushButton(tr("Disconnect"), objectName="danger")
        self.disconnect_button.clicked.connect(self.disconnect_asked)
        self.services_button = QPushButton(tr("Check streaming services again"))
        self.services_button.clicked.connect(self.check_services)
        for widget in (
            self.status_detail,
            self.usage,
            self.services,
            self.connect_button,
            self.best_button,
            self.disconnect_button,
            self.services_button,
        ):
            layout.addWidget(widget)
        self.tor = TorPanel()
        layout.addWidget(self.tor)
        divider = QFrame(objectName="divider")
        divider.setFixedHeight(1)
        layout.addSpacing(8)
        layout.addWidget(divider)
        layout.addSpacing(4)
        layout.addWidget(label(tr("Selected server"), "heading"))
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        self.details = {}
        for key, title in (
            ("name", tr("Server")),
            ("address", tr("Address")),
            ("country", tr("Country")),
            ("protocol", tr("Protocol")),
            ("exit", tr("Exit address")),
            ("uptime", tr("Uptime")),
            ("logs", tr("Keeps logs")),
            ("operator", tr("Operator")),
            ("message", tr("Message")),
            ("source", tr("Source")),
        ):
            value = label("–", wrap=True)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.details[key] = value
            form.addRow(label(title, "muted"), value)
        layout.addLayout(form)
        layout.addSpacing(8)
        self.selected_services = Verdicts(table=True)
        layout.addWidget(self.selected_services)
        layout.addStretch(1)
        area = QScrollArea(objectName="card")  # On a small screen not everything fits.
        area.setWidget(side)
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # Some languages need more room for the longest button.
        buttons = self.best_button, self.connect_button, self.disconnect_button, self.services_button
        for button in buttons:
            button.ensurePolished()
        area.setMinimumWidth(max(290, max(button.sizeHint().width() for button in buttons) + 34))
        side.setAutoFillBackground(False)
        area.viewport().setAutoFillBackground(False)
        return area

    # -- filtering ----------------------------------------------------------

    def set_servers(self, servers: list[Server]) -> None:
        self.servers = servers
        counts: dict[str, list] = {}
        for server in servers:
            counts.setdefault(server.country_code, [server.country, 0])[1] += 1
        ordered = sorted(counts.items(), key=lambda item: (-item[1][1], item[0]))
        # Ticked countries stay in the list even while they have no server.
        missing = [code for code in self.filters.countries if code not in counts]
        self.country_menu.fill(
            [
                (
                    "",
                    [
                        *(
                            (code, f"{countries.name(code, name)} ({count})")
                            for code, (name, count) in ordered
                        ),
                        *((code, f"{countries.name(code)} (0)") for code in missing),
                    ],
                )
            ]
        )
        self.country_menu.set_ticked(self.filters.countries)
        self._size_columns()
        self.refresh()

    def set_country(self, code: str) -> None:
        """Follow the country chosen on the main screen."""
        self.country_menu.set_ticked([code] if code else [])
        self._filters_changed()

    def _show_filters(self) -> None:
        """Make the widgets show the filters."""
        f = self.filters
        boxes = (
            self.match_box,
            self.protocol_box,
            *self.numbers.values(),
            self.offline_box,
            self.star_box,
            self.same_box,
        )
        for box in boxes:
            box.blockSignals(True)
        self.country_menu.set_ticked(f.countries)
        self.service_menu.set_ticked(f.services)
        self.status_menu.set_ticked(f.statuses)
        self.source_menu.set_ticked(f.sources)
        self.match_box.setCurrentIndex(int(f.any_service))
        self.protocol_box.setCurrentIndex(self.protocol_box.findData(f.protocol))
        for name, box in self.numbers.items():
            box.setValue(getattr(f, name))
        self.offline_box.setChecked(f.hide_unusable)
        self.star_box.setChecked(f.favourites)
        self.same_box.setChecked(f.same_country)
        for box in boxes:
            box.blockSignals(False)
        self.match_box.setVisible(len(f.services) > 1)
        self.offline_box.setEnabled(not f.statuses)  # The chosen statuses decide.
        count = f.count_more() + f.favourites
        arrow = "▴" if self.more_button.isChecked() else "▾"
        self.more_button.setText(
            (tr("More filters ({n})", n=count) if count else tr("More filters")) + " " + arrow
        )

    def _filters_changed(self, *_) -> None:
        self.filters = Filters(
            countries=self.country_menu.ticked(),
            services=self.service_menu.ticked(),
            any_service=self.match_box.currentData(),
            statuses=self.status_menu.ticked(),
            sources=self.source_menu.ticked(),
            hide_unusable=self.offline_box.isChecked(),
            protocol=self.protocol_box.currentData(),
            same_country=self.same_box.isChecked(),
            favourites=self.star_box.isChecked(),
            **{name: box.value() for name, box in self.numbers.items()},
        )
        self.storage.settings.filters = self.filters.save()
        self._show_filters()
        self.storage.save_settings()
        self.refresh()

    def clear_filters(self) -> None:
        self.use_filters(Filters(), "")

    def use_filters(self, filters: Filters, search: str) -> None:
        self.filters = filters
        self._show_filters()
        self.search_box.setText(search)
        self._filters_changed()

    def _matches(self, unusable: bool = False) -> list[Server]:
        settings = self.storage.settings
        hidden, favourites = set(settings.hidden), set(settings.favourites)
        search, found = self.search_box.text(), []
        for server in self.servers:
            result = self.storage.results.get(server.key)
            if (
                server.key not in hidden
                and self.filters.fits(server, result, search=search, favourite=server.key in favourites)
                and (unusable or self.filters.passes(server, result))
            ):
                found.append(server)
        return found

    def _values(self, name: str) -> list[float]:
        """What one of the number filters looks at, of the servers that all others let through."""
        others, results = replace(self.filters, **{name: 0}), self.storage.results
        favourites, found = self.storage.settings.favourites, []
        for server in self.servers:
            result = results.get(server.key)
            if (
                server.key in self.storage.settings.hidden
                or not others.fits(
                    server, result, search=self.search_box.text(), favourite=server.key in favourites
                )
                or not others.passes(server, result)
            ):
                continue
            value = (
                server.sessions
                if name == "max_users"
                else server.uptime_ms / 3_600_000
                if name == "min_uptime"
                else None
                if not result
                else result.ping
                if name == "max_ping"
                else result.speed or None
                if name == "min_speed"
                else 100 * result.good / result.tried
                if result.tried
                else None
            )
            if value is not None:
                found.append(value)
        return found

    def _unusable(self) -> dict[str, int]:
        """Servers that are, or would be, shown if it were not for "Hide unusable", by status."""
        everything = replace(self.filters, hide_unusable=False)
        results, counts = self.storage.results, dict.fromkeys(UNUSABLE, 0)
        for server in self._matches(unusable=True):
            result = results.get(server.key)
            if result and result.status in counts and everything.passes(server, result):
                counts[result.status] += 1
        return {status: count for status, count in counts.items() if count}

    def _to_test(self) -> list[Server]:
        """Shown servers, and those hidden only because of an earlier result."""
        return self._matches(unusable=True)

    def refresh(self) -> None:
        self.model.show(self._matches())
        count = len(self.model.rows)
        self.count.setText(
            self._tested or tr("{shown} of {total} servers", shown=count, total=len(self.servers))
        )
        unusable = {} if self.filters.statuses or self._testing else self._unusable()
        self.unusable_button.setVisible(bool(unusable))
        self.unusable_button.setText(
            tr(
                "Show unusable servers ({kinds})",
                kinds=", ".join(f"{tr(STATUS_NAMES[status])}: {count}" for status, count in unusable.items()),
            )
            if self.filters.hide_unusable
            else tr("Hide unusable")
        )
        self.clear_button.setEnabled(bool(self.search_box.text()) or self.filters != Filters())
        self.table.setVisible(count > 0)
        self.empty.setVisible(count == 0)
        self.empty.setText(
            tr("Loading servers…")
            if self._loading and not self.servers
            else tr("No servers loaded. Check your internet connection, then choose Update list.")
            if not self.servers
            else self._why_none()
        )
        self._selection_changed()

    def _why_none(self) -> str:
        results = self.storage.results
        if any(self.filters.unanswered(server, results.get(server.key)) for server in self._to_test()):
            return tr(
                "No tested servers match these filters, but some servers have not been "
                "fully tested yet. Choose “Test shown servers”."
            )
        if self.unusable_button.isVisibleTo(self):
            return tr(
                "None of these servers worked in the latest test. Test them again later, or "
                "choose another country."
            )
        return tr("No servers match these filters.")

    def _sort(self, column: int, order: Qt.SortOrder) -> None:
        self.model.column = column
        self.model.descending = order == Qt.SortOrder.DescendingOrder
        self.refresh()

    # -- selection ----------------------------------------------------------

    def selected(self) -> list[Server]:
        return [
            self.model.rows[index.row()]
            for index in self.table.selectionModel().selectedRows()
            if index.row() < len(self.model.rows)
        ]

    def _selection_changed(self) -> None:
        chosen = self.selected()
        one = chosen[0] if len(chosen) == 1 else None
        result = self.storage.results.get(one.key) if one else None
        values = (
            {}
            if not one
            else {
                "name": one.hostname,
                "address": one.ip,
                "logs": one.log_policy,
                "message": one.message,
                **{
                    key: cell_text(key, one, result, False)
                    for key in ("country", "protocol", "exit", "uptime", "operator", "source")
                },
            }
        )
        self.selected_services.show_results(
            result.services if result else {},
            one.country_code if one else "",
            self._confirmed.seen_by("netflix", result.address) if result else (),
        )
        for key, widget in self.details.items():
            widget.setText(values.get(key) or "–")
        self._update_buttons()

    def _update_buttons(self) -> None:
        idle = not self._active and not self._testing
        chosen = self.selected()
        self.connect_button.setVisible(not self._active)
        self.best_button.setVisible(not self._active)
        self.disconnect_button.setVisible(self._active)
        self.connect_button.setEnabled(not self._active and len(chosen) == 1)
        self.best_button.setEnabled(not self._active and bool(self.model.rows))
        self.refresh_button.setEnabled(idle and not self._loading)
        # Through a VPN, the results would describe the wrong connection.
        self.test_button.setEnabled(idle and bool(self._to_test()))
        self.test_selected_button.setEnabled(idle and bool(chosen))
        # What cannot be used during a test makes room for what can.
        for button in (self.refresh_button, self.test_button, self.test_selected_button):
            button.setVisible(not self._testing)
        self.cancel_button.setVisible(self._testing)
        self.progress.setVisible(self._testing or self._loading)

    def _connect_selected(self) -> None:
        chosen = self.selected()
        if len(chosen) == 1 and not self._active:
            self.connect_asked.emit(chosen[0])

    def _toggle(self, name: str, servers: list[Server]) -> None:
        keys = getattr(self.storage.settings, name)
        add = any(server.key not in keys for server in servers)
        for server in servers:
            if add and server.key not in keys:
                keys.append(server.key)
            elif not add and server.key in keys:
                keys.remove(server.key)
        self.storage.save_settings()
        self.refresh()

    def _toggle_favourite(self) -> None:
        self._toggle("favourites", self.selected())

    def _menu(self, position) -> None:
        chosen = self.selected()
        if not chosen:
            return
        idle = not self._active and not self._testing
        menu = QMenu(self)
        connect = menu.addAction(tr("Connect"), self._connect_selected)
        connect.setEnabled(not self._active and len(chosen) == 1)
        menu.addAction(tr("Test"), lambda: self.test_selected.emit(chosen)).setEnabled(idle)
        menu.addSeparator()
        stars = self.storage.settings.favourites
        menu.addAction(
            tr("Add to favourites")
            if any(s.key not in stars for s in chosen)
            else tr("Remove from favourites"),
            self._toggle_favourite,
        )
        menu.addAction(tr("Never show this server"), lambda: self._toggle("hidden", chosen))
        menu.addSeparator()
        menu.addAction(
            tr("Copy address"),
            lambda: QGuiApplication.clipboard().setText("\n".join(server.ip for server in chosen)),
        )
        mine = [server for server in chosen if server.source == sources.OWN]
        if mine:
            menu.addAction(tr("Remove from my profiles"), lambda: self.remove_profiles.emit(mine)).setEnabled(
                idle
            )
        export = menu.addAction(tr("Save profile…"), lambda: self.export_profile.emit(chosen[0]))
        export.setEnabled(len(chosen) == 1)
        menu.exec(self.table.viewport().mapToGlobal(position))

    def _column_menu(self, place) -> None:
        menu = QMenu(self)
        for number, column in enumerate(COLUMNS):
            if column.key == "name" or not self._offered(column.key):
                continue  # Something has to stay.
            action = menu.addAction(tr(column.title))
            action.setCheckable(True)
            action.setChecked(not self.table.isColumnHidden(number))
            action.toggled.connect(lambda on, n=number: self._show_column(n, on))
        menu.addSeparator()
        menu.addAction(tr("Reset column widths"), self._usual_widths)
        menu.exec(place)

    def _show_column(self, number: int, on: bool) -> None:
        self.table.setColumnHidden(number, not on)
        self._size_columns()
        settings = self.storage.settings
        # A service taken out in the settings keeps the choice for when it comes back.
        settings.hidden_columns = [
            column.key
            for n, column in enumerate(COLUMNS)
            if self.table.isColumnHidden(n)
            and self._offered(column.key)
            or not self._offered(column.key)
            and column.key in settings.hidden_columns
        ]
        self.storage.save_settings()

    def export_csv(self, path: str, rows: list[Server] | None = None) -> None:
        """Write these rows, or those that are shown. Raises OSError."""
        favourites = self.storage.settings.favourites
        with open(path, "w", newline="", encoding="utf-8-sig") as file:
            writer = csv.writer(file)
            columns = [column for column in COLUMNS if self._offered(column.key)]
            writer.writerow([tr(column.title) for column in columns])
            for server in self.model.rows if rows is None else rows:
                result = self.storage.results.get(server.key)
                values = [cell_text(c.key, server, result, server.key in favourites) for c in columns]
                values[columns.index(COLUMNS[INDEX["local"]])] = ", ".join(
                    f"{services.ALL[key].name} {mark(verdict(server, result, services.ALL[key]))}"
                    for key in local_results(server, result)
                )
                # A volunteer's text must not become a formula in a spreadsheet.
                writer.writerow(["'" + v if v[:1] in "=+-@\t" and v else v for v in values])

    # -- what the window tells us to show -----------------------------------

    def show_state(
        self,
        *,
        state: str,
        detail: str,
        shade: str,
        found: dict,
        code: str,
        busy: bool,
        active: bool,
        testing: bool,
        loading: bool,
        done: int,
        total: int,
        can_check: bool,
        usage: str,
        seen: list[tuple[str, bool | None]] = (),
    ) -> None:
        self._active, self._testing, self._loading = active, testing, loading
        self.status.setText(
            {
                engine.DISCONNECTED: tr("Not connected"),
                engine.CONNECTING: tr("Connecting…"),
                engine.CONNECTED: tr("Connected"),
                engine.RECONNECTING: tr("Reconnecting…"),
                engine.FAILED: tr("Could not connect"),
            }[state]
        )
        color(self.status, shade)
        self.status_detail.setText(detail)
        self.status_detail.setVisible(bool(detail))
        self.show_usage(usage)
        self.services.show_results(found, code, seen)
        self.spinner.setVisible(busy)
        self.services_button.setVisible(can_check)
        self.progress.setRange(0, 0 if loading and not testing else total)
        self.progress.setValue(done)
        self._tested = tr("{done} of {total} tested", done=done, total=total) if testing else ""
        self._update_buttons()

    def show_usage(self, text: str) -> None:
        self.usage.setText(text)
        self.usage.setVisible(bool(text))
