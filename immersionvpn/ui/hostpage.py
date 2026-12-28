"""The host view: what sharing the own internet connection means, and the switch for it."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..core.i18n import N_, tr
from ..core.storage import Settings
from ..hosting.host import HIDDEN, KEPT_DAYS, LISTED, OFF, STARTING, STOPPING, Status
from . import theme
from .widgets import color, label, rename

# Also what the terminal says before hosting starts.
WARNINGS = (
    (
        N_("Guests' activity appears to come from you"),
        N_(
            "Websites, your internet provider and the police see your address, not theirs. If a guest "
            "breaks the law, you may be the one who has to explain it."
        ),
    ),
    (
        N_("Strangers use your internet connection"),
        N_(
            "It can become slower, and the data guests use counts as yours. Do not host if your data "
            "is limited."
        ),
    ),
    (
        N_("Your address becomes public"),
        N_("While you host, anyone can see your address and country in the public list."),
    ),
    (
        N_("It may not be allowed"),
        N_(
            "Many internet providers, workplaces and schools forbid it, and so do some countries. "
            "Check first, and share only your own connection."
        ),
    ),
)


def _bytes(count: int) -> str:
    if count < 1_000_000_000:
        return f"{count / 1_000_000:.0f} MB"
    return f"{count / 1_000_000_000:.1f} GB"


class HostPage(QWidget):
    start_asked = pyqtSignal()
    stop_asked = pyqtSignal()
    again = pyqtSignal()
    agreed = pyqtSignal(bool)
    changed = pyqtSignal(str, int)  # A setting and its new value.

    def __init__(self, settings: Settings):
        super().__init__()
        column = QWidget()
        column.setMaximumWidth(640)
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(label(tr("Host a server"), "title"))
        layout.addWidget(
            label(
                tr(
                    "Let other users of this app see the internet from your country, through your internet "
                    "connection."
                ),
                "muted",
                wrap=True,
            )
        )
        layout.addWidget(self._build_warnings())
        layout.addWidget(self._build_controls(settings))
        layout.addWidget(
            label(
                tr(
                    "Guests cannot reach your home network, and the port used for sending spam is "
                    "blocked. This app records on this computer which addresses connected and when, for "
                    "{days} days, but not what guests visit.",
                    days=KEPT_DAYS,
                ),
                "muted",
                wrap=True,
            )
        )
        layout.addStretch(1)
        row = QHBoxLayout(self)
        row.setContentsMargins(28, 20, 28, 20)
        row.addStretch(1)
        row.addWidget(column, 20)
        row.addStretch(1)

    def _build_warnings(self) -> QWidget:
        card = QFrame(objectName="warning")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 14, 16, 14)
        layout.setSpacing(3)
        title = label(tr("Read this before you start"), "cardTitle")
        color(title, theme.current.bad)
        layout.addWidget(title)
        for name, text in WARNINGS:
            layout.addSpacing(5)
            layout.addWidget(label(tr(name), "heading", wrap=True))
            layout.addWidget(label(tr(text), wrap=True))
        return card

    def _build_controls(self, settings: Settings) -> QWidget:
        card = QFrame(objectName="card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 14, 16, 14)
        layout.setSpacing(10)
        self.state = label(name="cardTitle")
        self.detail = label(name="muted", wrap=True)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.state)
        layout.addWidget(self.detail)
        self.choices = QWidget()
        grid = QGridLayout(self.choices)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        self.boxes: dict[str, QSpinBox] = {}
        for line, (name, text, suffix) in enumerate(
            (
                ("host_guests", tr("Maximum guests at once"), ""),
                ("host_speed", tr("Total speed for all guests"), " Mbps"),
                ("host_port", tr("Port"), ""),
            )
        ):
            box = self.boxes[name] = QSpinBox()
            box.setRange(*Settings.RANGES[name])
            if name == "host_port":
                box.setSpecialValueText(tr("Automatic"))
                box.setKeyboardTracking(False)  # Only the finished number is of interest.
                box.setToolTip(
                    tr(
                        "The port that guests connect to. Set it yourself if you "
                        "configure your router manually. 0 picks a free port."
                    )
                )
            box.setValue(getattr(settings, name))
            box.setSuffix(suffix)
            box.setAccessibleName(text)
            box.setMinimumWidth(110)
            box.valueChanged.connect(lambda value, n=name: self.changed.emit(n, value))
            grid.addWidget(label(text), line, 0)
            grid.addWidget(box, line, 1)
        grid.setColumnStretch(2, 1)
        layout.addWidget(self.choices)
        self.agree = QCheckBox(tr("I understand the risks and want to share my connection"))
        self.agree.setChecked(settings.host_accepted)
        self.agree.toggled.connect(self.agreed)
        layout.addWidget(self.agree)
        buttons = QHBoxLayout()
        self.button = QPushButton(objectName="primary")
        self.button.clicked.connect(self._pressed)
        self.retry = QPushButton(tr("Check again"))
        self.retry.clicked.connect(self.again)
        buttons.addWidget(self.button)
        buttons.addWidget(self.retry)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        return card

    def show_choices(self, settings: Settings) -> None:
        """After something else has changed them."""
        for name, box in self.boxes.items():
            box.blockSignals(True)
            box.setValue(getattr(settings, name))
            box.blockSignals(False)

    def _pressed(self) -> None:
        for box in self.boxes.values():
            box.interpretText()  # A number may have been typed just now.
        (self.start_asked if self._off else self.stop_asked).emit()

    def show_status(self, status: Status, step: str, reason: str) -> None:
        """``step`` is what starting waits for, ``reason`` why hosting is not possible now."""
        self._off = off = status.state == OFF
        self.state.setText(
            {
                OFF: tr("Not hosting"),
                STARTING: tr("Starting…"),
                LISTED: tr("You are hosting a server"),
                HIDDEN: tr("Your server is not listed yet"),
                STOPPING: tr("Stopping…"),
            }[status.state]
        )
        c = theme.current
        color(self.state, {LISTED: c.good, HIDDEN: c.warn}.get(status.state, c.text))
        problem = reason or status.problem if off else status.problem
        lines = [tr(problem) if problem else "", tr(step) if status.state == STARTING else ""]
        if status.state in (LISTED, HIDDEN):
            numbers = [tr("Port {port}", port=status.port)]
            if status.state == LISTED:
                numbers = [
                    tr("Guests: {n}", n=status.guests),
                    tr("Data used: {amount}", amount=_bytes(status.down + status.up)),
                    tr("Address {address}", address=status.address),
                    *numbers,
                ]
            lines.append("  ·  ".join(numbers))
            if status.state == LISTED:
                lines.append(tr("Keep this computer on. Connecting to a VPN ends hosting."))
        self.detail.setText("\n".join(filter(None, lines)))
        self.detail.setVisible(bool(self.detail.text()))
        color(self.detail, c.bad if problem and not reason else c.muted)
        for part in (self.choices, self.agree):
            part.setVisible(off)
        self.retry.setVisible(status.state == HIDDEN)
        self.button.setText(tr("Start hosting") if off else tr("Stop hosting"))
        rename(self.button, "primary" if off else "danger")
        self.button.setEnabled(
            status.state != STOPPING and (not off or not reason and self.agree.isChecked())
        )
