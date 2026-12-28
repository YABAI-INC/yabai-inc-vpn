"""The first screen: pick a country, then pick one of its best servers."""

from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from ..core import countries
from ..core.i18n import tr
from ..core.storage import TestResult
from ..finding import services
from ..finding.confirmed import Confirmed
from ..finding.servers import Server
from ..finding.tester import CROWDED
from ..vpn import engine
from . import globe, motion, theme
from .accuracy import ProfileMenu
from .globe import BUSY, DONE, IDLE, PROBLEM, Globe
from .widgets import FLAG, Flow, Verdicts, Waiting, color, flag, label, rename

CHOICES = 3
SMALL, LARGE = 148, 270  # The globe beside servers, and while there are none to show.


def speed_text(result: TestResult) -> str:
    if not result.speed:
        return ""
    return tr("{speed} Mbps", speed=f"{result.speed:.0f}" if result.speed >= 10 else f"{result.speed:.1f}")


class ServerCard(QFrame):
    """One server to choose, described by what matters to a viewer."""

    chosen = pyqtSignal(object)
    starred = pyqtSignal(object)

    def __init__(self):
        super().__init__(objectName="card")
        self.server: Server | None = None
        self.star = QPushButton(objectName="star")
        self.star.clicked.connect(lambda: self.starred.emit(self.server))
        self.title = label(name="cardTitle")
        self.services = Verdicts()
        self.detail = label(name="muted")
        self.button = QPushButton(tr("Connect"), objectName="primary")
        self.button.setMinimumWidth(110)
        self.button.clicked.connect(lambda: self.chosen.emit(self.server))
        text = QVBoxLayout()
        text.setSpacing(3)
        for widget in (self.title, self.services, self.detail):
            text.addWidget(widget)
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 12, 16, 12)
        row.addLayout(text, 1)
        row.addWidget(self.star)
        row.addWidget(self.button)

    def show_server(
        self,
        server: Server,
        result: TestResult,
        wanted: list[services.Service],
        ready: bool,
        favourite: bool,
        seen: list[tuple[str, bool | None]] = (),
    ) -> None:
        self.server = server
        show_star(self.star, favourite)
        speed = speed_text(result)
        if speed:
            quality = (
                tr("Very fast")
                if result.speed >= 25
                else tr("Fast")
                if result.speed >= 10
                else tr("Usable")
                if result.speed >= 4
                else tr("Slow")
            )
            self.title.setText(f"{quality} · {speed}")
        else:
            self.title.setText(tr("Measuring speed…") if not ready else tr("Speed not measured"))
        self.services.show_results(
            {s.key: result.services[s.key] for s in wanted if s.key in result.services},
            server.country_code,
            seen,
        )
        details = [tr("{ping} ms", ping=result.ping), server.hostname]
        if server.sessions > CROWDED:
            details.append(tr("busy"))
        self.detail.setText("  ·  ".join(details))
        self.button.setEnabled(ready)
        self.button.setAccessibleName(f"{tr('Connect')}: {self.title.text()}, {server.hostname}")


def show_star(button: QPushButton, favourite: bool) -> None:
    button.setText("★" if favourite else "☆")
    button.setToolTip(tr("Remove from favourites") if favourite else tr("Add to favourites"))
    button.setAccessibleName(button.toolTip())


class SimplePage(QWidget):
    country_chosen = pyqtSignal(str)
    accuracy_asked = pyqtSignal()
    profiles_changed = pyqtSignal()
    services_asked = pyqtSignal()  # The settings, where more of them can be added.
    starred = pyqtSignal(object)
    server_chosen = pyqtSignal(object)
    choose_for_me = pyqtSignal()
    again = pyqtSignal()
    stop = pyqtSignal()
    disconnect_asked = pyqtSignal()
    check_services = pyqtSignal()
    service_ticked = pyqtSignal(str, bool)

    def __init__(self, shown: list[services.Service], confirmed: Confirmed):
        """``shown`` are the services that can be ticked."""
        super().__init__()
        self._confirmed = confirmed
        self._shown = shown
        self._testing = False
        self._seen = ""  # What kind of picture is shown. Another one comes smoothly.
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_choose())
        self.pages.addWidget(self._build_connected())
        column = QWidget()
        column.setMaximumWidth(640)
        inner = QVBoxLayout(column)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.addWidget(self.pages)
        self.transition = motion.Transition(self)
        row = QHBoxLayout(self)
        row.setContentsMargins(28, 20, 28, 24)
        row.addStretch(1)
        row.addWidget(column, 20)
        row.addStretch(1)

    def _build_choose(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.country_box = QComboBox(objectName="country")
        self.country_box.setAccessibleName(tr("Country"))
        self.country_box.setMaxVisibleItems(7)  # So that the list stays inside the window.
        self.country_box.setIconSize(FLAG)
        self.country_box.setItemDelegate(QStyledItemDelegate(self.country_box))  # With more room.
        self.country_box.activated.connect(
            lambda: self.country_chosen.emit(self.country_box.currentData() or "")
        )
        self.service_boxes: dict[str, QCheckBox] = {}
        self._offered = QWidget()
        self._ticks = ticks = QGridLayout(self._offered)
        ticks.setContentsMargins(0, 0, 0, 0)
        ticks.setHorizontalSpacing(18)
        ticks.setVerticalSpacing(8)
        if self._shown:  # Every service can be taken off in the settings.
            ticks.addWidget(label(tr("Streaming services"), "muted"), 0, 1)
        for number, service in enumerate(self._shown):
            self.service_boxes[service.key] = box = QCheckBox(service.name)
            box.clicked.connect(lambda on, key=service.key: self.service_ticked.emit(key, on))
            ticks.addWidget(box, number // 3, 2 + number % 3)
        edit = QPushButton(tr("Edit…"), objectName="small")
        edit.setToolTip(tr("Streaming services"))
        edit.setAccessibleName(f"{tr('Streaming services')}: {edit.text()}")
        edit.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        edit.clicked.connect(self.services_asked)
        ticks.addWidget(edit, 0, 5)
        ticks.setColumnStretch(6, 1)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        keep = self.progress.sizePolicy()
        keep.setRetainSizeWhenHidden(True)  # So that nothing jumps.
        self.progress.setSizePolicy(keep)
        self.message = label(name="muted", wrap=True)
        self.again_button = QPushButton(tr("Test again"))
        self.again_button.clicked.connect(lambda: (self.stop if self._testing else self.again).emit())
        self.accuracy_button = QPushButton()
        self.accuracy_button.setToolTip(
            tr("Checks the best servers with your Netflix account for more accurate results")
        )
        self.accuracy_button.clicked.connect(self.accuracy_asked)
        self.accuracy_button.hide()
        self.profile_menu = ProfileMenu(self._confirmed)
        self.profile_menu.changed.connect(self.profiles_changed)
        self.profile_menu.hide()
        self._line = line = QHBoxLayout()
        line.addWidget(self.message, 1)
        line.addWidget(self.accuracy_button)
        line.addWidget(self.profile_menu)
        line.addWidget(self.again_button)
        self.cards = [ServerCard() for _ in range(CHOICES)]
        self.choose_button = QPushButton(tr("Choose for me"), objectName="choose")
        self.choose_button.setToolTip(tr("Connects to the best server, and tries the next one if it fails"))
        self.choose_button.clicked.connect(self.choose_for_me)

        self.globe = Globe(LARGE)
        self._controls = QWidget()
        choose = QVBoxLayout(self._controls)
        choose.setContentsMargins(0, 0, 0, 0)
        choose.setSpacing(10)
        choose.addStretch(1)
        self.title = label(tr("Not connected"), "title")
        choose.addWidget(self.title)
        choose.addWidget(self.country_box)
        choose.addWidget(self.choose_button)
        choose.addStretch(1)
        self._top = row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        row.setSpacing(24)
        row.addWidget(self.globe)
        row.addWidget(self._controls)
        self._page = layout
        layout.addStretch(0)
        layout.addLayout(row)
        layout.addSpacing(4)
        layout.addWidget(self._offered)
        self.known = QWidget()  # One click to where the user was before.
        self._known = Flow()
        self.known.setLayout(self._known)
        self._known.addWidget(label(tr("Connect again:"), "muted"))
        self.known_buttons: list[QPushButton] = []
        layout.addWidget(self.known)
        self._results = QWidget()
        below = QVBoxLayout(self._results)
        below.setContentsMargins(0, 0, 0, 0)
        below.setSpacing(10)
        below.addWidget(self.progress)
        below.addLayout(line)
        for card in self.cards:
            card.chosen.connect(self.server_chosen)
            card.starred.connect(self.starred)
            below.addWidget(card)
        self.waiting = [Waiting() for _ in range(CHOICES)]
        for card in self.waiting:
            below.addWidget(card)
        layout.addWidget(self._results)
        layout.addStretch(1)
        self._compact: bool | None = None
        self._arrange(False)
        return page

    def _arrange(self, compact: bool) -> None:
        """With servers to show, the globe makes room for them. Without, it is large, and
        everything is in the middle, so that the window does not look empty."""
        if compact == self._compact:
            return
        self._compact = compact
        middle = Qt.AlignmentFlag.AlignCenter
        self.globe.grow(SMALL if compact else LARGE)
        self._top.setDirection(
            QBoxLayout.Direction.LeftToRight if compact else QBoxLayout.Direction.TopToBottom
        )
        self._top.setAlignment(self.globe, Qt.AlignmentFlag(0) if compact else middle)
        self._top.setAlignment(
            self._controls, Qt.AlignmentFlag(0) if compact else Qt.AlignmentFlag.AlignHCenter
        )
        self._top.setStretch(1, int(compact))
        self._controls.setMinimumWidth(0 if compact else 440)
        self.title.setAlignment(Qt.AlignmentFlag.AlignLeft if compact else middle)
        self.message.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter if compact else middle
        )
        self._line.setDirection(
            QBoxLayout.Direction.LeftToRight if compact else QBoxLayout.Direction.TopToBottom
        )
        for button in (self.accuracy_button, self.profile_menu, self.again_button):
            self._line.setAlignment(button, Qt.AlignmentFlag(0) if compact else middle)
        self._ticks.setColumnStretch(0, int(not compact))
        self._known.center = not compact
        self._known.invalidate()
        self._page.setStretch(0, int(not compact))

    def _build_connected(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        self._card = card = QFrame(objectName="card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)
        self.status = label(name="status", center=True, wrap=True)
        self.where = label(center=True, wrap=True)
        self.connected_globe = Globe(196)
        self.services = Verdicts(table=True)
        self.server_line = label(name="muted", center=True, wrap=True)
        self.usage = label(name="muted", center=True)
        self.usage.setToolTip(tr("Time and data since connecting"))
        self.star = QPushButton(objectName="star")
        self.star.clicked.connect(lambda: self.starred.emit(self._server))
        self._server: Server | None = None
        self.open_buttons = [QPushButton() for _ in services.MAJOR]
        for number, button in enumerate(self.open_buttons):
            button.clicked.connect(lambda *_, n=number: self._open(n))
        self._sites: list[str] = []
        self.connected_profile_menu = ProfileMenu(self._confirmed)
        self.connected_profile_menu.changed.connect(self.profiles_changed)
        self.services_button = QPushButton(tr("Check streaming services again"), objectName="quiet")
        self.services_button.clicked.connect(self.check_services)
        self.disconnect_button = QPushButton(tr("Disconnect"), objectName="danger")
        self.disconnect_button.setMinimumSize(220, 38)
        self.disconnect_button.clicked.connect(self.disconnect_asked)
        center = Qt.AlignmentFlag.AlignCenter
        layout.addWidget(self.connected_globe, alignment=center)
        for widget in (self.status, self.where):
            layout.addWidget(widget)
        line = QHBoxLayout()
        line.addStretch(1)
        line.addWidget(self.server_line)
        line.addWidget(self.star)
        line.addStretch(1)
        layout.addLayout(line)
        layout.addWidget(self.usage)
        layout.addSpacing(4)
        layout.addWidget(self.services, alignment=center)
        layout.addWidget(self.connected_profile_menu, alignment=center)
        opening = QHBoxLayout()
        opening.addStretch(1)
        for button in self.open_buttons:
            opening.addWidget(button)
        opening.addStretch(1)
        layout.addLayout(opening)
        layout.addSpacing(14)
        layout.addWidget(self.disconnect_button, alignment=center)
        layout.addWidget(self.services_button, alignment=center)
        outer.addStretch(1)
        outer.addWidget(card)
        outer.addStretch(1)
        return page

    def _open(self, number: int) -> None:
        QDesktopServices.openUrl(QUrl("https://" + services.SITES[self._sites[number]]))

    # -- moving from one picture to the next --------------------------------

    def _scene(self) -> motion.Scene:
        if self.pages.currentIndex():
            return motion.Scene(self, self.connected_globe, {"card": self._card})
        return motion.Scene(
            self,
            self.globe,
            {
                "controls": self._controls,
                "offered": self._offered,
                "known": self.known,
                "results": self._results,
            },
        )

    def _before(self, picture: str) -> motion.Scene | None:
        """Called before something changes: what is shown now, if ``picture`` is another one."""
        changed, self._seen = picture != self._seen and bool(self._seen), picture
        if not changed or not self.isVisible() or globe._still():
            return None
        return self._scene()

    def _after(self, before: motion.Scene | None) -> None:
        if not before:
            return
        page = self.pages.currentWidget()
        inside = [
            part.layout() for part in (self._controls, self._offered, self.known, self._results, self._card)
        ]
        # Everything has to be in its new place already: the parts tell the page what they
        # need, and then share out what they were given.
        for layout in (*inside, self._top, page.layout(), *inside):
            layout.invalidate()
            layout.activate()
        ball = self.connected_globe if self.pages.currentIndex() else self.globe
        self.transition.play(before, self._scene(), ball)

    # -- what the window tells us to show -----------------------------------

    def show_known(self, known: list[tuple[Server, bool]], ready: bool) -> None:
        """``known`` are servers used or marked before, and whether each is a favourite."""
        while len(self.known_buttons) < len(known):
            button = QPushButton(objectName="filter")
            button.clicked.connect(lambda *_, b=button: self.server_chosen.emit(b.server))
            self.known_buttons.append(button)
            self._known.addWidget(button)
        for button in self.known_buttons[len(known) :]:
            button.hide()
        for button, (server, favourite) in zip(self.known_buttons, known):
            button.server = server
            place = countries.name(server.country_code, server.country)
            button.setIcon(flag(server.country_code))
            button.setIconSize(FLAG)
            button.setText(f"{'★ ' if favourite else ''}{place} · {server.hostname}".replace("&", "&&"))
            button.setToolTip(tr("One of your favourites") if favourite else tr("The last server"))
            button.setEnabled(ready)
            button.show()
        self.known.setVisible(bool(known))

    def set_countries(self, counts: dict[str, tuple[str, int]], chosen: str) -> None:
        """``counts`` maps a code to the feed's own name and how many servers it has."""
        if self.country_box.view().isVisible():  # Do not take the list away from a reader.
            later = QTimer(self, singleShot=True)
            later.timeout.connect(lambda: self.set_countries(counts, self.country_box.currentData() or ""))
            later.start(500)
            return
        self.country_box.clear()
        self.country_box.addItem(tr("Choose a country"), "")
        for code, (fallback, count) in sorted(counts.items(), key=lambda item: (-item[1][1], item[0])):
            self.country_box.addItem(flag(code), f"{countries.name(code, fallback)}   ({count})", code)
        if chosen and chosen not in counts:  # Still chosen, even while it has no servers.
            self.country_box.addItem(flag(chosen), f"{countries.name(chosen)}   (0)", chosen)
        self.country_box.setCurrentIndex(max(0, self.country_box.findData(chosen)))

    def show_services(self, wanted: list[services.Service], country: str) -> None:
        for service in self._shown:
            box = self.service_boxes[service.key]
            usable = not country or services.offered_in(service, country)
            box.setChecked(service in wanted)
            box.setEnabled(usable)
            box.setToolTip("" if usable else tr("Not available in the selected country"))

    def show_choices(
        self,
        choices: list[tuple[Server, TestResult]],
        wanted: list[services.Service],
        favourites: list[str],
        *,
        message: str,
        testing: bool,
        done: int,
        total: int,
        can_test: bool,
        can_choose: bool,
        accuracy: str = "",
    ) -> None:
        """``accuracy`` is what to call the button for signing in, if it is of use."""
        before = self._before("servers" if choices else "waiting" if testing else "empty")
        self.pages.setCurrentIndex(0)
        self._arrange(testing or bool(choices))
        self.message.setText(message)
        self.message.setVisible(bool(message))
        self.globe.show_state(self.country_box.currentData() or "", BUSY if testing else IDLE)
        self.progress.setVisible(testing)
        self.progress.setRange(0, total if done else 0)  # Moving until the first result.
        self.progress.setValue(done)
        self._testing = testing
        self.again_button.setText(tr("Stop") if testing else tr("Test again"))
        self.again_button.setVisible(can_test or testing)
        self.accuracy_button.setText(accuracy)
        self.accuracy_button.setVisible(bool(accuracy) and (can_test or testing))
        self.profile_menu.show_account()
        self.profile_menu.setVisible(
            services.NETFLIX in wanted and (can_test or testing) and bool(self._confirmed.account("netflix"))
        )
        for number, card in enumerate(self.cards):
            card.setVisible(number < len(choices))
            if number < len(choices):
                card.show_server(
                    *choices[number],
                    wanted,
                    ready=not testing,
                    favourite=choices[number][0].key in favourites,
                    seen=self._confirmed.seen_by("netflix", choices[number][1].address),
                )
        for number, card in enumerate(self.waiting):
            card.setVisible(testing and number >= len(choices))
        self.choose_button.setEnabled(can_choose)
        self._results.setVisible(testing or bool(message) or can_test)
        self._after(before)

    def show_connection(
        self,
        state: str,
        country: str,
        code: str,
        detail: str,
        server: Server,
        found: dict[str, list[str]],
        *,
        problem: bool,
        busy: bool,
        can_check: bool,
        usage: str,
        favourite: bool,
        seen: list[tuple[str, bool | None]] = (),
    ) -> None:
        before = self._before("connection")
        if self.pages.currentIndex() != 1:
            self.pages.setCurrentIndex(1)
            self.pages.currentWidget().setFocus()  # Not on the button that ends it all.
        c = theme.current
        text, shade = {
            engine.CONNECTING: (tr("Connecting to {country}…", country=country), c.text),
            engine.RECONNECTING: (tr("Reconnecting…"), c.warn),
        }.get(state, (tr("Connected to {country}", country=country), c.good))
        if problem:
            text, shade = tr("Connected, but there is a problem"), c.bad
        self.status.setText(text)
        color(self.status, shade)
        self.where.setText(detail)
        self.where.setVisible(bool(detail))
        self.connected_globe.show_state(code, PROBLEM if problem else BUSY if busy else DONE)
        self.services.show_results(found, code, seen)
        self.connected_profile_menu.show_account()
        self.connected_profile_menu.setVisible(
            can_check and "netflix" in found and bool(self._confirmed.account("netflix"))
        )
        self._server = server
        self.server_line.setText(server.hostname)
        show_star(self.star, favourite)
        self.show_usage(usage)
        self._sites = (
            []
            if problem
            else [key for key, answer in found.items() if services.works(services.ALL[key], answer, code)][
                : len(self.open_buttons)
            ]
        )
        for number, button in enumerate(self.open_buttons):
            button.setVisible(number < len(self._sites))
            if number < len(self._sites):
                button.setText(tr("Open {name}", name=services.ALL[self._sites[number]].name))
        self.services_button.setVisible(can_check)
        connecting = state == engine.CONNECTING
        self.disconnect_button.setText(tr("Cancel") if connecting else tr("Disconnect"))
        rename(self.disconnect_button, "" if connecting else "danger")
        self._after(before)

    def show_usage(self, text: str) -> None:
        self.usage.setText(text)
        self.usage.setVisible(bool(text))
