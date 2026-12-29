"""Small pieces that both screens use."""

from __future__ import annotations

import html
from collections.abc import Callable, Iterable
from functools import cache, lru_cache
from pathlib import Path

from PyQt6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    pyqtSignal,
)
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from ..core import countries, system
from ..core.i18n import N_, tr
from ..finding import netflix, services
from ..vpn import engine
from . import theme

VERDICT_NAMES = {
    netflix.FULL: N_("Likely works"),
    services.COUNTRY: N_("Right country"),
    netflix.ORIGINALS: N_("Originals only"),
    services.WRONG_COUNTRY: N_("Wrong country"),
    services.UNCONFIRMED: N_("Country unknown"),
    netflix.BLOCKED: N_("Blocked"),
    netflix.ERROR: N_("Test failed"),
    netflix.CONFIRMED: N_("Works"),
    services.UNSURE: N_("May work"),
}
_TIPS = {
    netflix.FULL: N_("The service accepts this server, but videos may still not play."),
    services.COUNTRY: N_("The service sees the right country. It checks for VPNs only when a video starts."),
    netflix.ORIGINALS: N_("The service has recognised the VPN and offers only its own titles."),
    services.WRONG_COUNTRY: N_("The service sees another country."),
    netflix.BLOCKED: N_("The service has recognised the VPN and refuses it."),
    netflix.ERROR: N_("The service gave no clear answer."),
    netflix.CONFIRMED: N_("Checked with a signed-in account: everything is available."),
    services.UNSURE: N_(
        "Accepted without signing in, but Netflix refuses many such servers once "
        "you are signed in. Use “Increase test accuracy” to check."
    ),
}


class Flow(QLayout):
    """Places widgets from left to right, and goes on below when a line is full.

    ``columns`` lines them up under each other. Otherwise the widgets that want
    to grow share what is left of their line.
    """

    _BETWEEN = 8  # Lines.

    def __init__(self, spacing: int = 8, columns: bool = False):
        super().__init__()
        self._items: list[QLayoutItem] = []
        self._columns = columns
        self.center = False  # Each line in the middle.
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: QLayoutItem | None) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._place(QRect(0, 0, width, 0), move=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.sizeHint())
        return size

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._place(rect, move=True)

    def _place(self, rect: QRect, move: bool) -> int:
        gap = self.spacing()
        shown = [(item, item.sizeHint()) for item in self._items if not item.isEmpty()]
        if not shown:
            return 0
        column = 0
        if self._columns:
            widest = max(size.width() for _, size in shown)
            fit = min(len(shown), max(1, (rect.width() + gap) // (widest + gap)))
            column = (rect.width() + gap) // fit - gap
            shown = [(item, QSize(column, size.height())) for item, size in shown]
        lines: list[list[tuple[QLayoutItem, QSize]]] = [[]]
        used = 0
        for item, size in shown:
            if lines[-1] and used + size.width() > rect.width():
                lines.append([])
                used = 0
            lines[-1].append((item, size))
            used += size.width() + gap
        y = rect.y()
        for line in lines:
            tall = max(size.height() for _, size in line)
            if move:
                left = rect.width() + gap - sum(size.width() + gap for _, size in line)
                growing = [
                    item
                    for item, _ in line
                    if not self._columns
                    and item.widget()
                    and item.widget().sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Expanding
                ]
                x = rect.x() + (max(0, left) // 2 if self.center else 0)
                for item, size in line:
                    width = size.width() + (max(0, left) // len(growing) if item in growing else 0)
                    item.setGeometry(
                        QRect(
                            QPoint(x, y + (tall - size.height()) // 2),
                            QSize(min(width, rect.width()), size.height()),
                        )
                    )
                    x += width + gap
            y += tall + self._BETWEEN
        return y - self._BETWEEN - rect.y()


def label(text: str = "", name: str = "", center: bool = False, wrap: bool = False) -> QLabel:
    widget = QLabel(text, objectName=name)
    # Some texts come from volunteers, so none may ever be read as HTML.
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(wrap)
    if center:
        widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return widget


FLAG = QSize(28, 16)  # With room on its right.


@cache
def flag(code: str) -> QIcon:
    """A country's flag. Unknown ones are empty, but as wide. The sheet is made by tools/make_art.py."""
    sheet, codes = _flags()
    wide, high = FLAG.width() * 3, FLAG.height() * 3
    if code not in codes:
        empty = QPixmap(wide, high)
        empty.fill(Qt.GlobalColor.transparent)
        return QIcon(empty)
    row, column = divmod(codes.index(code), sheet.width() // wide)
    return QIcon(sheet.copy(column * wide, row * high, wide, high))


@lru_cache(maxsize=1)
def _flags() -> tuple[QPixmap, list[str]]:
    return (QPixmap(system.asset("flags.png")), Path(system.asset("flags.txt")).read_text("ascii").split())


def color(widget: QWidget, value: str) -> None:
    widget.setStyleSheet(f"color: {value}")


def rename(widget: QWidget, name: str) -> None:
    """Give a widget that is already visible the style of another name."""
    if widget.objectName() != name:
        widget.setObjectName(name)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def mark(verdict: str) -> str:
    return (
        "✓"
        if verdict in (netflix.FULL, services.COUNTRY, netflix.CONFIRMED)
        else "?"
        if verdict in (netflix.ERROR, services.UNCONFIRMED, services.UNSURE)
        else "✕"
    )


def shade(verdict: str) -> str:
    c = theme.current
    return {
        "": "",
        netflix.FULL: c.good,
        services.COUNTRY: c.good,
        netflix.BLOCKED: c.bad,
        netflix.CONFIRMED: c.good,
        netflix.ERROR: c.muted,
        services.UNSURE: c.muted,
    }.get(verdict, c.warn)


def status_text(verdict: str, region: str = "") -> str:
    if not verdict:
        return "–"
    text = tr(VERDICT_NAMES.get(verdict, verdict))
    if region and verdict == services.WRONG_COUNTRY:
        return f"{text} ({countries.name(region)})"
    return text


def tip(verdict: str) -> str:
    return tr(_TIPS[verdict]) if verdict in _TIPS else ""


def profiles_tip(text: str, seen: list[tuple[str, bool | None]]) -> str:
    """``text``, and below it which Netflix profiles work with a server."""
    if not seen:
        return text
    c, lines = theme.current, []
    for name, works in seen:
        sign, value = {True: ("✓", c.good), False: ("✕", c.bad), None: ("–", c.muted)}[works]
        more = f" ({tr('not checked')})" if works is None else ""
        lines.append(f'<span style="color: {value}">{sign}</span>&nbsp; {html.escape(name + more)}')
    # Otherwise a tip has the colour of what it belongs to.
    return f'<div style="color: {c.text}"><p>{html.escape(text)}</p><p>{"<br>".join(lines)}</p></div>'


class Verdicts(QWidget):
    """What each service said, as short marks in rows or as a small table."""

    def __init__(self, table: bool = False):
        super().__init__()
        self.table = table
        self.labels: list[QLabel] = []
        self._across = 2 if table else 4
        self._layout = QGridLayout(self)
        self._layout.setHorizontalSpacing(24 if table else 14)
        self._layout.setVerticalSpacing(7 if table else 2)
        if not table:
            self._layout.setColumnStretch(self._across, 1)
        self._layout.setContentsMargins(0, 0, 0, 0)

    def show_results(
        self, found: dict[str, list[str]], country: str, seen: list[tuple[str, bool | None]] = ()
    ) -> None:
        """``seen`` is what each Netflix profile saw, if there are several."""
        items = []
        working = ", ".join(name for name, works in seen if works)
        for key, service in services.ALL.items():  # Always in the same order.
            answer = found.get(key)
            if not answer:
                continue
            verdict = services.verdict(service, answer, country)
            profiles = seen if service is services.NETFLIX else ()
            about, more = profiles_tip(tip(verdict), profiles), bool(profiles)
            if self.table:
                text = status_text(verdict, answer[1])
                if working and verdict == netflix.CONFIRMED:
                    text += f" ({working})"  # The profile to watch with.
                items += [
                    (service.name, theme.current.muted, about, more),
                    (f"{mark(verdict)}  {text}", shade(verdict), about, more),
                ]
            else:
                items.append((f"{mark(verdict)} {service.name}", shade(verdict), about, more))
        while len(self.labels) < len(items):
            widget, number = label(), len(self.labels)
            self._layout.addWidget(widget, number // self._across, number % self._across)
            self.labels.append(widget)
        for widget in self.labels[len(items) :]:
            widget.hide()
        for widget, (text, value, about, more) in zip(self.labels, items):
            widget.setText(text)
            font = widget.font()
            font.setUnderline(more)  # There is a list to see when pointing at it.
            widget.setFont(font)
            widget.setToolTip(about)
            color(widget, value)
            widget.show()
        self.setVisible(bool(items))


class Waiting(QFrame):
    """The outline of a server that is still looked for."""

    def __init__(self):
        super().__init__(objectName="card")
        self.setFixedHeight(82)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.current.raised))
        for x, y, wide, high in (
            (17, 17, 130, 12),
            (17, 38, 230, 9),
            (17, 56, 150, 9),
            (self.width() - 127, 25, 110, 32),
        ):
            painter.drawRoundedRect(QRectF(x, y, wide, high), 3, 3)


class ViewSwitch(QWidget):
    """Names beside each other, with a line that slides below the chosen one."""

    chosen = pyqtSignal(int)

    def __init__(self, names: tuple[str, ...]):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.buttons = [QPushButton(name, objectName="view") for name in names]
        for number, button in enumerate(self.buttons):
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            button.clicked.connect(lambda *_, n=number: self._clicked(n))
            row.addWidget(button)
        self.current = 0
        self._at = 0.0  # Where the line is: 0 is the first name, 1 the second.
        self._marked: set[int] = set()
        self._slide = QVariantAnimation(self, duration=220)
        self._slide.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._slide.valueChanged.connect(self._moved)

    def mark(self, number: int, on: bool) -> None:
        """A green dot, for something that goes on there while another view is shown."""
        (self._marked.add if on else self._marked.discard)(number)
        self.buttons[number].setToolTip(tr("You are hosting a server") if on else "")
        self.update()

    def _clicked(self, number: int) -> None:
        changed = number != self.current
        self.show_current(number)
        if changed:
            self.chosen.emit(number)

    def show_current(self, number: int) -> None:
        self.current = number
        for each, button in enumerate(self.buttons):
            button.setChecked(each == number)
        self._slide.stop()
        if self.isVisible():
            self._slide.setStartValue(self._at)
            self._slide.setEndValue(float(number))
            self._slide.start()
        else:
            self._moved(float(number))

    def _moved(self, value: float) -> None:
        self._at = value
        self.update()

    def paintEvent(self, event) -> None:
        before = min(int(self._at), len(self.buttons) - 2)
        part = self._at - before
        first, second = (button.geometry() for button in self.buttons[before : before + 2])
        left = first.left() + (second.left() - first.left()) * part
        wide = first.width() + (second.width() - first.width()) * part
        painter = QPainter(self)
        painter.fillRect(QRectF(left, self.height() - 3, wide, 3), QColor(theme.current.mark))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.current.good))
        for number in self._marked:
            place = self.buttons[number].geometry()
            painter.drawEllipse(QPointF(place.right() - 7, place.center().y() + 1), 3, 3)


class Switch(QCheckBox):
    """Turns a whole feature on or off, while a tick is for a detail of it."""

    WIDE, HIGH = 34, 18

    def sizeHint(self) -> QSize:
        text = self.fontMetrics().size(Qt.TextFlag.TextShowMnemonic, self.text())
        return QSize(self.WIDE + 9 + text.width() + 4, max(self.HIGH + 4, text.height()))

    def hitButton(self, place: QPoint) -> bool:
        return self.rect().contains(place)

    def paintEvent(self, event) -> None:
        c, on, right = theme.current, self.isChecked(), self.isRightToLeft()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        left = self.width() - self.WIDE - 1 if right else 1
        track = QRectF(left, (self.height() - self.HIGH) / 2, self.WIDE, self.HIGH)
        # The same colours as a tick.
        back = QColor((c.strong if c is theme.LIGHT else c.action) if on else c.surface)
        painter.setPen(
            QPen(
                QColor(c.accent if self.hasFocus() else back if on else c.muted), 2 if self.hasFocus() else 1
            )
        )
        painter.setBrush(back)
        painter.drawRoundedRect(track.adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c.surface if on else c.muted))
        size = self.HIGH - 8
        painter.drawRoundedRect(
            QRectF(
                track.right() - size - 4 if on != right else track.left() + 4, track.top() + 4, size, size
            ),
            2,
            2,
        )
        painter.setPen(QColor(c.text if self.isEnabled() else c.muted))
        gap = self.WIDE + 9
        painter.drawText(
            self.rect().adjusted(0 if right else gap, 0, -gap if right else 0, 0),
            Qt.AlignmentFlag.AlignVCenter
            | (Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft)
            | Qt.TextFlag.TextShowMnemonic,
            self.text(),
        )


class InfoButton(QPushButton):
    """A small "i" that explains something when pointed at or pressed."""

    def __init__(self, text: str):
        super().__init__("i", objectName="info")
        self.setFixedSize(20, 20)
        self.setToolTip(text)
        self.setAccessibleName(text)
        self.clicked.connect(
            lambda: QToolTip.showText(self.mapToGlobal(QPoint(0, self.height())), text, self)
        )


class StepBox(QSpinBox):
    """A limit whose arrows follow what there is: each press leaves out a few servers more, or
    fewer, and never nearly all at once. 0 means no limit.

    ``highest`` says that the limit is a maximum. No limit then lies above all others.
    """

    SHARE = 0.08  # Of the servers, for each press.

    def __init__(self, steps: Iterable[int], highest: bool, values: Callable[[], list[float]]):
        super().__init__()
        self._steps, self._highest, self._values = sorted(steps), highest, values

    def stepEnabled(self) -> QSpinBox.StepEnabledFlag:
        flag = QSpinBox.StepEnabledFlag
        if not self.value():  # From here a limit can only become stricter.
            return flag.StepDownEnabled if self._highest else flag.StepUpEnabled
        return flag.StepUpEnabled | flag.StepDownEnabled

    def stepBy(self, steps: int) -> None:
        for _ in range(abs(steps)):
            self.setValue(self._next(steps > 0))

    def _next(self, up: bool) -> int:
        now = self.value()
        if not now and up == self._highest:
            return 0
        if up:
            ahead = [step for step in self._steps if step > now]
        else:
            ahead = [step for step in reversed(self._steps) if step < now or not now]
        if not ahead:
            return 0 if up == self._highest else now
        values = self._values()

        def passing(limit: int) -> int:
            return sum(not limit or (value <= limit if self._highest else value >= limit) for value in values)

        before, least = passing(now), max(1, round(len(values) * self.SHARE))
        looser = up == self._highest
        if looser and before == len(values):
            return 0
        moves = [step for step in ahead if abs(passing(step) - before) >= least]
        some = [step for step in ahead if passing(step) != before]
        return (moves or some or ahead)[0]


class StayingMenu(QMenu):
    """A menu that stays open while its items are ticked."""

    @staticmethod
    def _stays(action) -> bool:
        return bool(action and action.isEnabled() and (action.isCheckable() or action.data()))

    def mouseReleaseEvent(self, event) -> None:
        action = self.activeAction()
        if self._stays(action):
            action.trigger()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        action = self.activeAction()
        if event.key() == Qt.Key.Key_Space and self._stays(action):
            action.trigger()
        else:
            super().keyPressEvent(event)


class CheckMenu(QPushButton):
    """A button that opens a list in which any number of items can be ticked."""

    changed = pyqtSignal()
    all_ticked = pyqtSignal()  # With "Select all". Comes before ``changed``.

    def __init__(self, title: str):
        super().__init__(objectName="filter")
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.title = title
        self.setAccessibleName(title)
        self.actions_by_key: dict[str, object] = {}
        self._ticked: list[str] = []
        self._names: dict[str, str] = {}
        self._alls: list[tuple[object, list[str]]] = []  # Each "Select all", and what it ticks.
        self.list = StayingMenu(self)
        self.setMenu(self.list)

    def fill(self, groups: list[tuple[str, list[tuple[str, str]]]]) -> None:
        """Groups of keys and names. A group with a title gets a list of its own."""
        self.list.clear()
        self.actions_by_key.clear()
        self._names = {key: name for _, items in groups for key, name in items}
        self._alls = []
        self._add_all(list(self._names), self.list)
        for title, items in groups:
            menu = self.list
            if title:
                menu = StayingMenu(title.replace("&", "&&"), self.list)
                self.list.addMenu(menu)
                if len(items) > 1:
                    self._add_all([key for key, _ in items], menu)
            for key, name in items:
                self._add(name, key, menu)
        self._show()

    def _add_all(self, keys: list[str], menu: QMenu) -> None:
        action = menu.addAction("")
        action.setData(True)  # The menu stays open.
        action.triggered.connect(lambda: self._tick_all(keys))
        menu.addSeparator()
        self._alls.append((action, keys))

    def _tick_all(self, keys: list[str]) -> None:
        if set(keys) <= set(self._ticked):
            self._ticked = [key for key in self._ticked if key not in keys]
        else:
            self._ticked = list(dict.fromkeys([*self._ticked, *keys]))
            if len(keys) == len(self._names):
                self.all_ticked.emit()
        self._show()
        self.changed.emit()

    def _add(self, name: str, key: str, menu: QMenu) -> None:
        action = menu.addAction(name.replace("&", "&&"))
        action.setCheckable(True)
        action.triggered.connect(lambda on, k=key: self._tick(k, on))
        self.actions_by_key[key] = action

    def _tick(self, key: str, on: bool) -> None:
        if on:
            self._ticked = [*(k for k in self._ticked if k != key), key]
        else:
            self._ticked = [k for k in self._ticked if k != key]
        self._show()
        self.changed.emit()

    def ticked(self) -> list[str]:
        return list(self._ticked)

    def set_ticked(self, keys: list[str]) -> None:
        self._ticked = list(dict.fromkeys(keys))
        self._show()

    def _show(self) -> None:
        for key, action in self.actions_by_key.items():
            action.setChecked(key in self._ticked)
        for action, keys in self._alls:
            action.setText(
                tr("Deselect all") if keys and set(keys) <= set(self._ticked) else tr("Select all")
            )
            action.setEnabled(bool(keys))
        names = [self._names.get(key, key) for key in self._ticked]
        text = (
            tr("{title}: any", title=self.title)
            if not names
            else tr("{title}: all", title=self.title)
            if len(names) > 1 and set(self._names) <= set(self._ticked)
            else tr("{title}: {value}", title=self.title, value=names[0] if len(names) == 1 else len(names))
        )
        self.setText(text.replace("&", "&&") + " ▾")
        self.setToolTip(", ".join(names))


class TorPanel(QFrame):
    """Opens a browser window that goes through Tor, and says what it is not."""

    asked = pyqtSignal()

    def __init__(self):
        super().__init__(objectName="card")
        self.warning = label(tr("Only for browsing"), wrap=True)
        self.status = label(name="muted", wrap=True)
        self.button = QPushButton()
        self.button.clicked.connect(self.asked)
        self.spinner = Spinner(20)
        head = QHBoxLayout()
        head.addWidget(label("Tor", "cardTitle"))
        head.addWidget(self.warning, 1)
        head.addWidget(self.spinner)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.addLayout(head)
        layout.addWidget(self.status)
        layout.addWidget(self.button)

    def show_state(self, state: str, message: str) -> None:
        color(self.warning, theme.current.bad)
        self.spinner.setVisible(state == engine.CONNECTING)
        self.button.setText(
            tr("Open a Tor window") if state in (engine.DISCONNECTED, engine.FAILED) else tr("Stop Tor")
        )
        if state == engine.CONNECTING:
            text = tr("Starting Tor…") + (f" {message} %" if message else "")
        elif state == engine.CONNECTED:
            address, _, code = message.partition(" ")
            text = tr(
                "Websites in the Tor window see {address} ({country}). Everything else "
                "uses your normal address.",
                address=address,
                country=countries.name(code, "?"),
            )
        elif state == engine.FAILED:
            text = tr(message)
        else:
            text = tr("All other windows and apps use your normal address.")
        self.status.setText(text)


class Spinner(QWidget):
    """A circle that turns for as long as it is visible."""

    def __init__(self, size: int):
        super().__init__()
        self.angle = 0
        self._timer = QTimer(self, interval=16)
        self._timer.timeout.connect(self._turn)
        self.setFixedSize(size, size)

    def _turn(self) -> None:
        self.angle = (self.angle + 6) % 360
        self.update()

    def showEvent(self, event) -> None:
        self._timer.start()

    def hideEvent(self, event) -> None:
        self._timer.stop()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = max(2, self.width() // 11)
        area = QRectF(self.rect()).adjusted(width, width, -width, -width)
        painter.setPen(QPen(QColor(theme.current.line), width))
        painter.drawEllipse(area)
        painter.setPen(QPen(QColor(theme.current.accent), width, cap=Qt.PenCapStyle.FlatCap))
        painter.drawArc(area, -self.angle * 16, 100 * 16)
