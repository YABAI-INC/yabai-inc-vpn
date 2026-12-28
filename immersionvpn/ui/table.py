"""The advanced view's table of servers."""

from __future__ import annotations


from PyQt6.QtCore import QAbstractTableModel, QEvent, QModelIndex, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QAbstractItemView, QTableView

from ..core.i18n import tr
from ..core.storage import FULL_UP, OK, Storage, TestResult
from ..finding import services
from ..finding.confirmed import Confirmed
from ..finding.servers import Server
from ..finding.tester import verdict
from . import theme
from .columns import COLUMNS, INDEX, LAST, STATUS_TIPS, cell_text, sort_value, why_empty
from .widgets import flag, profiles_tip, shade, tip


class ServerModel(QAbstractTableModel):
    """The visible rows, already filtered and sorted.

    Doing both here, once per update, is far cheaper than a proxy model that
    calls back into Python for every comparison while results stream in.
    """

    def __init__(self, storage: Storage, confirmed: Confirmed):
        super().__init__()
        self.storage, self._confirmed = storage, confirmed
        self.rows: list[Server] = []
        self.column, self.descending = INDEX["status"], False

    def show(self, servers: list[Server]) -> None:
        key = COLUMNS[self.column].key
        favourites = set(self.storage.settings.favourites)
        wanted = services.wanted(self.storage.settings)
        known, unknown = [], []
        for server in servers:
            value = sort_value(
                key, server, self.storage.results.get(server.key), server.key in favourites, wanted
            )
            (unknown if value is LAST else known).append((value, server.hostname, server))
        known.sort(key=lambda item: item[:2], reverse=self.descending)
        rows = [item[2] for item in (*known, *unknown)]
        if [server.key for server in rows] == [server.key for server in self.rows]:
            self.rows = rows
            if rows:
                self.dataChanged.emit(self.index(0, 0), self.index(len(rows) - 1, len(COLUMNS) - 1))
            return
        self.layoutAboutToBeChanged.emit()
        before = self.persistentIndexList()
        keys = [self.rows[index.row()].key for index in before]
        self.rows = rows
        places = {server.key: row for row, server in enumerate(rows)}
        self.changePersistentIndexList(
            before,
            [
                self.index(places[key], index.column()) if key in places else QModelIndex()
                for key, index in zip(keys, before)
            ],
        )
        self.layoutChanged.emit()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            column = COLUMNS[section]
            if role == Qt.ItemDataRole.DisplayRole:
                return tr(column.title)
            if role == Qt.ItemDataRole.ToolTipRole:
                return tr(column.tip) if column.tip else None
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return (
                    Qt.AlignmentFlag.AlignRight if column.right else Qt.AlignmentFlag.AlignLeft
                ) | Qt.AlignmentFlag.AlignVCenter
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        server, key = self.rows[index.row()], COLUMNS[index.column()].key
        result = self.storage.results.get(server.key)
        if role == Qt.ItemDataRole.DisplayRole:
            return cell_text(key, server, result, server.key in self.storage.settings.favourites)
        if role == Qt.ItemDataRole.DecorationRole and key == "country":
            return flag(server.country_code)
        if role == Qt.ItemDataRole.ForegroundRole:
            value = self._shade(key, server, result)
            return QColor(value) if value else None
        if role == Qt.ItemDataRole.ToolTipRole:
            if result and key == "status":
                return tr(STATUS_TIPS.get(result.status, "")) or None
            if key in services.ALL and (text := tip(verdict(server, result, services.ALL[key]))):
                return profiles_tip(text, self._confirmed.seen_by(key, result.address))
            return why_empty(key, server, result) or None
        if role == Qt.ItemDataRole.TextAlignmentRole and COLUMNS[index.column()].right:
            return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        return None

    @staticmethod
    def _shade(key: str, server: Server, result: TestResult | None) -> str:
        c = theme.current
        if key == "star":
            return c.star
        if result and key == "status":
            return {OK: c.good, FULL_UP: c.warn}.get(result.status, c.bad)
        if result and key in services.ALL:
            return shade(verdict(server, result, services.ALL[key]))
        return ""


class FrozenTable(QTableView):
    """A table whose first columns stay in place while the others scroll sideways.

    A second view of the same rows lies over the left edge and shows only those
    columns; Qt's "frozen column" example does the same.
    """

    FROZEN = 3  # The star, the country and the server's name.

    def __init__(self):
        super().__init__()
        self.frozen = QTableView(self, objectName="frozen")
        self.frozen.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.frozen.verticalHeader().hide()
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.frozen.viewport().installEventFilter(self)
        self.frozen.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.frozen.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.viewport().stackUnder(self.frozen)
        # No lambda for the headers: Python may free it while Qt still calls it, which ends the app.
        self.horizontalHeader().sectionResized.connect(self._resized)
        self.horizontalHeader().sectionMoved.connect(self._moved)
        self.frozen.horizontalHeader().sectionResized.connect(self._frozen_resized)
        self.verticalHeader().sectionResized.connect(self._row_resized)
        self.frozen.verticalScrollBar().valueChanged.connect(self.verticalScrollBar().setValue)
        self.verticalScrollBar().valueChanged.connect(self.frozen.verticalScrollBar().setValue)
        self.frozen.horizontalHeader().sortIndicatorChanged.connect(self.horizontalHeader().setSortIndicator)
        self.horizontalHeader().sortIndicatorChanged.connect(self.frozen.horizontalHeader().setSortIndicator)

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:  # Sideways.
            turned = event.angleDelta()
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - (turned.y() or turned.x()))
            event.accept()
        else:
            super().wheelEvent(event)

    def eventFilter(self, watched, event) -> bool:
        if (
            event.type() == QEvent.Type.Wheel
            and watched is self.frozen.viewport()
            and event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self.wheelEvent(event)
            return True
        return super().eventFilter(watched, event)

    def setModel(self, model) -> None:
        super().setModel(model)
        self.frozen.setModel(model)
        self.frozen.setSelectionModel(self.selectionModel())
        for column in range(model.columnCount()):
            self.frozen.setColumnHidden(column, column >= self.FROZEN)
        self._place()

    def setColumnHidden(self, column: int, hide: bool) -> None:
        super().setColumnHidden(column, hide)
        if column < self.FROZEN:
            self.frozen.setColumnHidden(column, hide)
            self._place()

    def setFont(self, font) -> None:
        super().setFont(font)
        self.frozen.setFont(font)

    def _resized(self, column: int, _, size: int) -> None:
        if column < self.FROZEN:
            self.frozen.setColumnWidth(column, size)
            self._place()

    def _row_resized(self, row: int, _, size: int) -> None:
        self.frozen.setRowHeight(row, size)

    def _frozen_resized(self, column: int, _, size: int) -> None:
        if size:  # Not hidden.
            self.setColumnWidth(column, size)

    def _moved(self, *_) -> None:
        """Keep the frozen columns first, in their own order."""
        header = self.horizontalHeader()
        header.blockSignals(True)
        for column in range(self.FROZEN):
            if header.visualIndex(column) != column:
                header.moveSection(header.visualIndex(column), column)
        header.blockSignals(False)

    def width_frozen(self) -> int:
        return sum(self.columnWidth(c) for c in range(self.FROZEN) if not self.isColumnHidden(c))

    def _place(self) -> None:
        frame = self.frameWidth()
        self.frozen.setGeometry(
            self.verticalHeader().width() + frame,
            frame,
            self.width_frozen(),
            self.viewport().height() + self.horizontalHeader().height(),
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place()

    def updateGeometries(self) -> None:
        super().updateGeometries()
        if hasattr(self, "frozen"):
            self._place()

    def scrollTo(self, index, hint=QAbstractItemView.ScrollHint.EnsureVisible) -> None:
        if index.column() >= self.FROZEN:  # Never under the frozen columns.
            super().scrollTo(index, hint)
        else:
            row = self.model().index(index.row(), self.FROZEN)
            super().scrollTo(row if row.isValid() else index, hint)
