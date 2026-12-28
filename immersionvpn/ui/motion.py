"""Smooth changes. In the simple view, the globe glides to its new place while the rest fades.
When another view is chosen, the window grows or shrinks to its size.

A view itself changes at once, so nothing else has to know about this. For a moment, a layer
above it shows the way from the picture before to the present one.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PyQt6.QtCore import (
    QEasingCurve,
    QElapsedTimer,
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
from PyQt6.QtGui import QColor, QPainter, QPixmap, QRegion
from PyQt6.QtWidgets import QWidget

from . import globe, theme

MILLISECONDS = 420
_RISE = 14  # How far below its place something new begins.


def _picture(widget: QWidget) -> QPixmap:
    ratio = widget.devicePixelRatioF()
    picture = QPixmap(widget.size() * ratio)
    picture.setDevicePixelRatio(ratio)
    picture.fill(Qt.GlobalColor.transparent)
    widget.render(picture, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
    return picture


class Scene:
    """Where everything is, and what it looks like."""

    def __init__(self, view: QWidget, ball: globe.Globe, parts: dict[str, QWidget]):
        def place(widget: QWidget) -> QRect:
            return QRect(widget.mapTo(view, QPoint()), widget.size())

        self.ball = QRectF(place(ball))
        ball.hollow = True  # It is drawn anew for each step instead.
        self.parts = {
            name: (place(widget), _picture(widget)) for name, widget in parts.items() if widget.isVisible()
        }
        ball.hollow = False


class Transition(QWidget):
    def __init__(self, view: QWidget):
        super().__init__(view)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._before: Scene | None = None
        self._after: Scene | None = None
        self._ball: globe.Globe | None = None
        self._at = 0.0
        self._steps = QVariantAnimation(self, duration=MILLISECONDS)
        self._steps.setStartValue(0.0)
        self._steps.setEndValue(1.0)
        self._steps.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._steps.valueChanged.connect(self._step)
        self._steps.finished.connect(self.hide)
        self.hide()

    def play(self, before: Scene, after: Scene, ball: globe.Globe) -> None:
        self._steps.stop()
        self._before, self._after, self._ball, self._at = before, after, ball, 0.0
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self._steps.start()

    def hideEvent(self, event) -> None:
        self._steps.stop()
        self._before = self._after = self._ball = None

    def _step(self, value: float) -> None:
        self._at = value
        self.update()

    def paintEvent(self, event) -> None:
        if not self._before:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), QColor(theme.current.window))
        now = self._at
        # The old goes before the new comes, so that two texts are hardly seen through each other.
        leaving, coming = max(0.0, 1 - now * 2.2), max(0.0, (now - 0.35) / 0.65)
        old, new = self._before.parts, self._after.parts
        for name in dict.fromkeys((*old, *new)):
            for parts, others, share, way in ((old, new, leaving, now), (new, old, coming, now - 1)):
                if name not in parts or not share:
                    continue
                place, picture = parts[name]
                spot = QPointF(place.topLeft())
                if name in others:  # On its way from one place to the other.
                    other = others[name][0]
                    spot += QPointF(
                        (other.center().x() - place.center().x()) * abs(way),
                        (other.top() - place.top()) * abs(way),
                    )
                elif parts is new:
                    spot.setY(spot.y() + _RISE * (1 - now))
                painter.setOpacity(share)
                painter.drawPixmap(spot, picture)
        painter.setOpacity(1)
        first, last = self._before.ball, self._after.ball
        size = first.width() + (last.width() - first.width()) * now
        middle = first.center() + (last.center() - first.center()) * now
        painter.translate(middle.x() - size / 2, middle.y() - size / 2)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._ball.draw(painter, size)


# -- the window's size --------------------------------------------------------

RESIZING = 300


@dataclass(frozen=True)
class Before:
    window: QRect
    page: QPixmap


class Resizing(QWidget):
    """The window grows or shrinks to another size, while one view fades into the other.

    The views are only pictures meanwhile: arranging hundreds of table cells for every step would
    make it stutter. The upper left corner stays where it is while the size changes: Windows shows
    a window at its new place before it is drawn again, so everything in it would tremble. If
    there is no room, the window therefore moves first and grows after that.
    """

    ended = pyqtSignal()

    @staticmethod
    def picture_of(window) -> Before | None:
        """Nothing if there should be no movement."""
        if (
            not RESIZING
            or not window.isVisible()
            or window.isMinimized()
            or window.isMaximized()
            or window.isFullScreen()
            or globe._still()
        ):
            return None
        return Before(window.geometry(), window.pages.grab())

    def __init__(
        self, window: QWidget, pages: QWidget, before: Before, target: QRect, fit: Callable[[], None]
    ):
        """``fit`` sets the limits of the size, which would be in the way until the end."""
        super().__init__(pages.parentWidget())
        self._window, self._pages, self._fit = window, pages, fit
        self._first, self._last = before.window, target
        self._focus = window.focusWidget()
        self._now = 0.0
        around = window.size() - pages.size()
        # Still shown while its picture is taken: Qt arranges what is hidden only once it is shown.
        pages.parentWidget().layout().removeWidget(pages)
        pages.resize(target.size() - around)
        self._old, self._new = before.page, pages.grab()
        pages.hide()
        pages.parentWidget().layout().addWidget(self, 1)
        self.show()
        self._moving = RESIZING // 2 if target.topLeft() != before.window.topLeft() else 0
        self._curve = QEasingCurve(QEasingCurve.Type.InOutQuad)
        self._clock = QElapsedTimer()
        # As often as the screen shows a picture. Qt's own animations keep to 60 a second.
        self._steps = QTimer(self, interval=max(4, int(1000 / (window.screen().refreshRate() or 60))))
        self._steps.setTimerType(Qt.TimerType.PreciseTimer)
        self._steps.timeout.connect(self._step)
        window.setMinimumSize(1, 1)
        window.setMaximumSize(16777215, 16777215)
        self._clock.start()
        self._steps.start()

    def _step(self) -> None:
        passed, first, last = self._clock.elapsed(), self._first, self._last
        if passed >= self._moving + RESIZING:
            self.finish()
            return

        def between(a: int, b: int, share: float) -> int:
            return round(a + (b - a) * self._curve.valueForProgress(share))

        if passed < self._moving or self._window.geometry().topLeft() != last.topLeft():
            share = min(1.0, passed / self._moving) if self._moving else 1.0
            self._window.setGeometry(
                QRect(
                    QPoint(
                        between(first.left(), last.left(), share), between(first.top(), last.top(), share)
                    ),
                    first.size(),
                )
            )
            return
        self._now = (passed - self._moving) / RESIZING
        self._window.setGeometry(
            QRect(
                last.topLeft(),
                QSize(
                    between(first.width(), last.width(), self._now),
                    between(first.height(), last.height(), self._now),
                ),
            )
        )
        self.update()

    def finish(self) -> None:
        if not self._window:
            return
        window, self._window = self._window, None
        self._steps.stop()
        window.setGeometry(self._last)
        self._fit()
        layout = self._pages.parentWidget().layout()
        layout.removeWidget(self)
        self.hide()
        layout.addWidget(self._pages, 1)
        self._pages.show()
        if self._focus and self._focus.isVisible():
            self._focus.setFocus()
        self.deleteLater()
        self.ended.emit()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.current.window))
        # One after the other: two views at once are hard to look at.
        for picture, share in ((self._old, 1 - self._now / 0.35), (self._new, (self._now - 0.35) / 0.5)):
            if share > 0:
                painter.setOpacity(min(1.0, share))
                painter.drawPixmap(0, 0, picture)
