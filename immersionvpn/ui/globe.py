"""The globe on the simple view: turns to the chosen country, and shows how things are going."""

from __future__ import annotations

import ctypes
import json
import sys
import time
from functools import lru_cache
from math import cos, radians, sin
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QWidget

from ..core import system
from . import theme

IDLE, BUSY, DONE, PROBLEM = "idle", "busy", "done", "problem"
_TURN = 9  # Degrees a second, while no country is chosen.
_STEP = 5  # Degrees between two lines of dots.


@lru_cache(maxsize=1)
def _world() -> tuple[list[tuple[float, float, float, float, bool]], dict[str, list[float]]]:
    """Dots, as sines and cosines of where they are and whether that is land; and the middle of
    each country. Made by tools/make_art.py."""
    data = json.loads(Path(system.asset("world.json")).read_text("utf-8"))
    land, dots = data["land"], []
    for south in range(_STEP // 2, 180, _STEP):
        latitude = radians(90 - south)
        around = max(1, round(cos(latitude) * 360 / _STEP))  # As far apart near the poles.
        for number in range(around):
            east = (number + 0.5) * 360 / around
            row = land[south * len(land) // 180]
            longitude = radians(east - 180)
            dots.append(
                (
                    sin(longitude),
                    cos(longitude),
                    sin(latitude),
                    cos(latitude),
                    row[int(east * len(row) / 360)] == "#",
                )
            )
    return dots, data["places"]


def _still() -> bool:
    """Whether the user has asked Windows for no animations."""
    if sys.platform != "win32":
        return False
    wanted = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(wanted), 0)
    return not wanted.value


class Globe(QWidget):
    def __init__(self, size: int):
        super().__init__()
        self.grow(size)
        self.place, self.state = "", IDLE
        self.hollow = False  # Takes up its room, but is not drawn; see motion.py.
        self.east, self.north = 20.0, 18.0  # What it shows in its middle.
        self._began = self._last = time.monotonic()
        self._timer = QTimer(self, interval=40)
        self._timer.timeout.connect(self._move)

    def grow(self, size: int) -> None:
        self.setFixedSize(size, size)

    def show_state(self, place: str, state: str) -> None:
        """``place`` is a country's code, or empty."""
        if (place, state) != (self.place, self.state):
            self.place, self.state = place, state
            if _still():
                self._arrive(1)
            elif self.isVisible():
                self._timer.start()
            self.update()

    def _arrive(self, share: float) -> None:
        """Turn a part of the way to the country, the shorter way round."""
        east, north = _world()[1].get(self.place, (self.east, 18.0))
        self.east += ((east - self.east + 180) % 360 - 180) * share
        self.north += (max(-50.0, min(50.0, north)) - self.north) * share

    def _move(self) -> None:
        now = time.monotonic()
        passed, self._last = min(0.2, now - self._last), now
        if self.place in _world()[1]:
            self._arrive(min(1, passed * 4))
        else:
            self.east += passed * _TURN * (5 if self.state == BUSY else 1)
            self.north += (18 - self.north) * min(1, passed * 4)
        self.update()

    def showEvent(self, event) -> None:
        if _still():
            self._arrive(1)
        else:
            self._last = time.monotonic()
            self._timer.start()

    def hideEvent(self, event) -> None:
        self._timer.stop()

    def paintEvent(self, event) -> None:
        if self.hollow:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.draw(painter, self.width())

    def draw(self, painter: QPainter, across: float) -> None:
        """As it is now, ``across`` pixels wide."""
        c, middle = theme.current, across / 2
        radius = middle - 8
        shade = QColor({DONE: theme.DARK.good, PROBLEM: theme.DARK.bad}.get(self.state, theme.YELLOW))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.NIGHT))
        painter.drawEllipse(QPointF(middle, middle), radius, radius)

        east, north = radians(self.east), radians(self.north)
        se, ce, sn, cn = sin(east), cos(east), sin(north), cos(north)
        sea, far, near = QPolygonF(), QPolygonF(), QPolygonF()
        out = radius - 5
        for sin_long, cos_long, sin_lat, cos_lat, land in _world()[0]:
            forward = cos_lat * (cos_long * ce + sin_long * se)
            depth = sin_lat * sn + forward * cn
            if depth > 0.08:
                spot = QPointF(
                    middle + out * cos_lat * (sin_long * ce - cos_long * se),
                    middle - out * (sin_lat * cn - forward * sn),
                )
                (sea if not land else near if depth > 0.45 else far).append(spot)
        wide = across / 48  # As coarse as the app's icon.
        for spots, color, size in (
            (sea, "#39414f", wide * 0.5),
            (far, "#96772a", wide),
            (near, theme.YELLOW, wide),
        ):
            painter.setPen(QPen(QColor(color), size, cap=Qt.PenCapStyle.SquareCap))
            painter.drawPoints(spots)

        moment = 0.0 if _still() else time.monotonic() - self._began
        if self.place in _world()[1]:
            self._draw_place(painter, across, out, shade, moment)
        ring = QRectF(0, 0, across, across).adjusted(3, 3, -3, -3)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(c.edge), 2))
        painter.drawEllipse(ring)
        if self.state == BUSY:
            painter.setPen(QPen(QColor(c.progress), 3, cap=Qt.PenCapStyle.FlatCap))
            for start in (0, 180):
                painter.drawArc(ring, int(-(moment * 200 % 360) + start) * 16, 70 * 16)
        elif self.state in (DONE, PROBLEM):
            painter.setPen(QPen(QColor(c.good if self.state == DONE else c.bad), 3))
            painter.drawEllipse(ring)

    def _draw_place(self, painter: QPainter, across: float, out: float, shade: QColor, moment: float) -> None:
        middle = across / 2
        east, north = map(radians, _world()[1][self.place])
        apart, up = east - radians(self.east), radians(self.north)
        if sin(north) * sin(up) + cos(north) * cos(apart) * cos(up) < 0.1:
            return  # Still on the other side.
        spot = QPointF(
            middle + out * cos(north) * sin(apart),
            middle - out * (sin(north) * cos(up) - cos(north) * cos(apart) * sin(up)),
        )
        size = across / 30
        wave = moment * (1.4 if self.state == BUSY else 0.6) % 1
        faint = QColor(shade)
        faint.setAlphaF(1 - wave)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(faint, 2))
        painter.drawEllipse(spot, size * (1 + wave * 3), size * (1 + wave * 3))
        painter.setPen(QPen(QColor(theme.NIGHT), 2))
        painter.setBrush(QColor("#ffffff") if self.state in (IDLE, BUSY) else shade)
        painter.drawEllipse(spot, size, size)
