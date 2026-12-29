"""Colours and styles, for light and dark."""

from __future__ import annotations

import os
from dataclasses import dataclass

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PyQt6.QtWidgets import QApplication

from ..core import i18n, system


@dataclass(frozen=True)
class Colors:
    window: str
    surface: str
    raised: str
    line: str  # Between parts.
    edge: str  # Around what can be used.
    text: str
    muted: str
    accent: str  # Links and focus.
    accent_hover: str
    action: str  # The one most important button.
    action_hover: str
    on_action: str  # Text on it.
    strong: str  # Buttons of which there are several. Their text is white.
    strong_hover: str
    danger: str
    good: str
    warn: str
    bad: str
    star: str
    selection: str
    mark: str  # The line below the chosen view.
    progress: str


# The icon's yellow, warmer and less loud, and its black. Everything else is a neutral grey, so
# that yellow means "this is what to press", green "works" and blue "a link, or chosen".
YELLOW, NIGHT = "#ffc629", "#14171d"
LIGHT = Colors(
    window="#f5f6f8",
    surface="#ffffff",
    raised="#eef0f3",
    line="#dce0e6",
    edge="#c0c6d0",
    text="#181b20",
    muted="#59616d",
    accent="#1d5fd1",
    accent_hover="#174da9",
    action=YELLOW,
    action_hover="#f7b500",
    on_action=NIGHT,
    strong="#242933",
    strong_hover="#3a4250",
    danger="#c0322b",
    good="#0f7a57",
    warn="#965800",
    bad="#c0322b",
    star="#e09a00",
    selection="#e3ecfb",
    mark="#f2ab00",
    progress="#f2ab00",
)
DARK = Colors(
    window="#121419",
    surface="#1b1e25",
    raised="#262a33",
    line="#323844",
    edge="#4a5262",
    text="#eceef2",
    muted="#a0a8b6",
    accent="#8ab6ff",
    accent_hover="#b3d0ff",
    action=YELLOW,
    action_hover="#ffd460",
    on_action=NIGHT,
    strong="#363d4b",
    strong_hover="#475062",
    danger="#ff8a80",
    good="#62d0a2",
    warn="#f0b35c",
    bad="#ff8a80",
    star=YELLOW,
    selection="#2a3954",
    mark=YELLOW,
    progress=YELLOW,
)

# Inter comes with the app and looks the same everywhere. It has no Chinese, Japanese or Korean
# characters, so the font that suits the language follows.
_FONTS = (
    {"ja": "Hiragino Sans", "ko": "Apple SD Gothic Neo", "zh_CN": "PingFang SC", "zh_TW": "PingFang TC"}
    if system.MAC
    else {
        "ja": "Yu Gothic UI",
        "ko": "Malgun Gothic",
        "zh_CN": "Microsoft YaHei UI",
        "zh_TW": "Microsoft JhengHei UI",
    }
    if system.WINDOWS
    else {
        "ja": "Noto Sans CJK JP",
        "ko": "Noto Sans CJK KR",
        "zh_CN": "Noto Sans CJK SC",
        "zh_TW": "Noto Sans CJK TC",
    }
)

_RIGHT_TO_LEFT = {"ar", "fa", "pnb", "ps", "sd", "ur"}

current = LIGHT
_loaded: list[int] = []  # Fonts.


def drawing() -> list[str]:
    """How Qt draws on Windows. With DirectWrite, its default, the fonts for Asian languages
    and signs such as ▾ took over 40 MB, more than a third of what the app needed."""
    if not system.WINDOWS or os.environ.get("QT_QPA_PLATFORM"):
        return []
    return ["-platform", "windows:nodirectwrite"]


def apply(app: QApplication, choice: str) -> None:
    """``choice`` is "light", "dark" or "" to follow the computer."""
    global current
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme"):  # Also darkens title bars. Needs Qt 6.8.
        hints.setColorScheme(
            {"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}.get(choice, Qt.ColorScheme.Unknown)
        )
    dark = choice == "dark" or (not choice and hints.colorScheme() == Qt.ColorScheme.Dark)
    current = c = DARK if dark else LIGHT
    app.setStyle("Fusion")
    app.setLayoutDirection(
        Qt.LayoutDirection.RightToLeft
        if i18n.language() in _RIGHT_TO_LEFT
        else Qt.LayoutDirection.LeftToRight
    )
    palette = QPalette()
    role = QPalette.ColorRole
    for which, color in (
        (role.Window, c.window),
        (role.WindowText, c.text),
        (role.Base, c.surface),
        (role.AlternateBase, c.raised),
        (role.Text, c.text),
        (role.Button, c.surface),
        (role.ButtonText, c.text),
        (role.ToolTipBase, c.surface),
        (role.ToolTipText, c.text),
        (role.Highlight, c.selection),
        (role.HighlightedText, c.text),
        (role.Link, c.accent),
        (role.PlaceholderText, c.muted),
    ):
        palette.setColor(which, QColor(color))
    for which in (role.Text, role.WindowText, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, which, QColor(c.muted))
    app.setPalette(palette)
    if not _loaded:
        _loaded.extend(
            QFontDatabase.addApplicationFont(system.asset(name))
            for name in ("Inter-Regular.ttf", "Inter-SemiBold.ttf")
        )
    font = QFont()
    own = _FONTS.get(i18n.language())
    font.setFamilies(["Inter", *([own] if own else []), *_FONTS.values()])
    font.setPointSizeF(13 if system.MAC else 9.5)  # The same size: a Mac's points are smaller.
    # Windows gives some kinds of widgets a font of their own.
    for kind in (
        None,
        "QAbstractItemView",
        "QHeaderView",
        "QListView",
        "QComboBoxListView",
        "QMenu",
        "QMessageBox",
        "QTipLabel",
    ):
        app.setFont(font, kind)
    app.setStyleSheet(_style(c))


def _style(c: Colors) -> str:
    kind = "light" if c is LIGHT else "dark"
    arrow, up, tick = (
        system.asset(f"{name}.png").replace("\\", "/")
        for name in (f"arrow-{kind}", f"arrow-up-{kind}", "tick-light" if kind == "light" else "tick-dark")
    )
    families = ", ".join(f"'{name}'" for name in QApplication.font().families())
    tick_back = c.strong if kind == "light" else c.action
    return f"""
QToolTip {{ background: {c.surface}; color: {c.text}; border: 1px solid {c.line}; padding: 4px; }}
QPushButton {{ background: {c.surface}; border: 1px solid {c.edge}; border-radius: 4px;
    padding: 7px 16px; }}
QPushButton:hover {{ background: {c.raised}; border-color: {c.muted}; }}
QPushButton:focus {{ border-color: {c.accent}; }}
QPushButton:pressed {{ background: {c.selection}; }}
QPushButton:disabled {{ color: {c.muted}; background: {c.window}; }}
QPushButton#primary, QPushButton#danger, QPushButton#choose {{ font-weight: 600; }}
QPushButton#choose {{ background: {c.action}; border-color: {c.action}; color: {c.on_action}; }}
QPushButton#choose:hover {{ background: {c.action_hover}; border-color: {c.action_hover}; }}
QPushButton#primary {{ background: {c.strong}; border-color: {c.strong}; color: white; }}
QPushButton#primary:hover {{ background: {c.strong_hover}; border-color: {c.strong_hover}; }}
QPushButton#danger {{ border-color: {c.danger}; color: {c.danger}; }}
QPushButton#danger:hover {{ background: {c.danger}; color: {c.surface}; }}
QPushButton#primary:focus, QPushButton#danger:focus, QPushButton#choose:focus {{
    border: 2px solid {c.accent}; padding: 6px 15px; }}
QPushButton#primary:disabled, QPushButton#danger:disabled, QPushButton#choose:disabled {{
    background: {c.raised}; border-color: {c.line}; color: {c.muted}; }}
QPushButton#choose, QPushButton#choose:focus {{ font-size: 14px; padding: 10px 20px; }}
QPushButton#quiet {{ background: transparent; border: 1px solid transparent; padding: 6px 12px; }}
QPushButton#quiet:hover {{ background: {c.raised}; border-color: {c.line}; }}
QPushButton#quiet:focus {{ border-color: {c.accent}; }}
QPushButton#quiet:disabled {{ color: {c.muted}; background: transparent; }}
QPushButton#filter {{ padding: 6px 10px; }}
QPushButton#menu {{ padding: 7px 8px; }}
QPushButton#small {{ background: transparent; border: none; padding: 1px 0; color: {c.accent}; }}
QPushButton#link {{ background: transparent; border: none; padding: 2px 0; color: {c.accent};
    text-decoration: underline; }}
QPushButton#small:hover, QPushButton#link:hover {{ color: {c.accent_hover};
    text-decoration: underline; }}
QPushButton#small:focus, QPushButton#link:focus {{ border: 1px solid {c.accent}; }}
QPushButton#info {{ background: transparent; border: 1px solid {c.muted}; border-radius: 10px;
    padding: 0; color: {c.muted}; font-weight: 600; }}
QPushButton#info:hover, QPushButton#info:focus {{ border-color: {c.accent}; color: {c.accent}; }}
QPushButton#strip {{ background: {c.raised}; border: none; border-bottom: 1px solid {c.line};
    border-radius: 0; padding: 7px; color: {c.accent}; text-decoration: underline; }}
QPushButton#strip:hover, QPushButton#strip:focus {{ color: {c.accent_hover}; }}
QPushButton#view {{ background: transparent; border: 1px solid transparent; padding: 14px 14px;
    color: {c.muted}; }}
QPushButton#view:hover, QPushButton#view:checked, QPushButton#view:focus {{ color: {c.text};
    border-color: transparent; }}
QPushButton#star {{ background: transparent; border: 1px solid transparent; padding: 4px 8px;
    font-size: 17px; color: {c.star}; }}
QPushButton#star:hover {{ border-color: {c.line}; }}
QPushButton#star:focus {{ border-color: {c.accent}; }}
QPushButton::menu-indicator {{ image: none; width: 0; }}
QCheckBox {{ spacing: 7px; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {c.muted}; border-radius: 4px;
    background: {c.surface}; }}
QCheckBox::indicator:checked {{ background: {tick_back}; border-color: {tick_back};
    image: url("{tick}"); }}
QCheckBox::indicator:focus {{ border: 2px solid {c.accent}; }}
QCheckBox::indicator:checked:disabled {{ background: {c.muted}; border-color: {c.muted}; }}
QCheckBox:disabled {{ color: {c.muted}; }}
QComboBox, QLineEdit {{ background: {c.surface}; border: 1px solid {c.edge};
    border-radius: 4px; padding: 6px 9px; selection-background-color: {c.selection};
    selection-color: {c.text}; }}
QComboBox:focus, QLineEdit:focus {{ border-color: {c.accent}; }}
QComboBox {{ combobox-popup: 0; }}
QComboBox::drop-down {{ border: none; width: 28px; }}
QComboBox::down-arrow {{ image: url("{arrow}"); width: 16px; height: 16px; }}
QSpinBox {{ background: {c.surface}; border: 1px solid {c.edge}; border-radius: 4px; min-height: 28px;
    padding: 0 0 0 8px; selection-background-color: {c.selection}; selection-color: {c.text}; }}
QSpinBox:focus {{ border-color: {c.accent}; }}
QSpinBox::up-button, QSpinBox::down-button {{ subcontrol-origin: border; width: 22px; border: none;
    background: transparent; }}
QSpinBox::up-button {{ subcontrol-position: top right; }}
QSpinBox::down-button {{ subcontrol-position: bottom right; }}
QSpinBox::up-arrow {{ image: url("{up}"); width: 12px; height: 12px; }}
QSpinBox::down-arrow {{ image: url("{arrow}"); width: 12px; height: 12px; }}
QSpinBox::up-arrow:off, QSpinBox::down-arrow:off {{ image: none; }}
QComboBox QAbstractItemView {{ background: {c.surface}; border: 1px solid {c.line};
    selection-background-color: {c.selection}; selection-color: {c.text}; outline: none; }}
QComboBox QAbstractItemView::item {{ min-height: 30px; padding: 0 8px; }}
QComboBox#country {{ font-size: 14px; padding: 9px 12px; }}
QFrame#header {{ background: {c.surface}; border: none; border-bottom: 1px solid {c.line}; }}
QFrame#card {{ background: {c.surface}; border: 1px solid {c.line}; border-radius: 4px; }}
QFrame#warning {{ background: {c.surface}; border: 1px solid {c.line}; border-left: 4px solid {c.bad};
    border-radius: 4px; }}
QFrame#divider {{ background: {c.line}; border: none; }}
QLabel#title, QLabel#status {{ font-size: 18px; font-weight: 600; }}
QLabel#cardTitle {{ font-size: 14px; font-weight: 600; }}
QLabel#heading {{ font-weight: 600; }}
QLabel#muted {{ color: {c.muted}; }}
QListWidget {{ background: {c.surface}; border: 1px solid {c.line}; padding: 4px; }}
QListWidget:focus, QTableView:focus {{ border-color: {c.accent}; }}
QTableView {{ background: {c.surface}; alternate-background-color: {c.surface};
    border: 1px solid {c.line}; selection-background-color: {c.selection};
    selection-color: {c.text}; }}
QTableView::item {{ padding: 0 6px; }}
QTableView#frozen {{ border: none; border-right: 1px solid {c.line}; }}
QHeaderView {{ font-family: {families}; font-size: {QApplication.font().pointSizeF()}pt; }}
QHeaderView::section {{ background: {c.raised}; color: {c.muted}; border: none;
    border-right: 1px solid {c.line}; border-bottom: 1px solid {c.line}; padding: 6px 8px; }}
QAbstractScrollArea::corner {{ background: transparent; border: none; }}
QTableCornerButton::section {{ background: {c.raised}; border: none; }}
QProgressBar {{ background: {c.line}; border: none; max-height: 3px; min-height: 3px; }}
QProgressBar::chunk {{ background: {c.progress}; }}
QPlainTextEdit {{ background: {c.surface}; border: 1px solid {c.line}; }}
QTabWidget::pane {{ border: 1px solid {c.line}; background: {c.surface}; }}
QTabBar::tab {{ background: transparent; color: {c.muted}; padding: 8px 16px;
    border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {c.text}; border-bottom-color: {c.mark}; }}
QSplitter::handle {{ background: transparent; }}
QMenu {{ background: {c.surface}; border: 1px solid {c.line}; padding: 2px; }}
QMenu::item {{ padding: 6px 22px; }}
QMenu::item:selected {{ background: {c.selection}; }}
QMenu::item:disabled {{ color: {c.muted}; }}
QMenu::separator {{ height: 1px; background: {c.line}; margin: 3px; }}
QScrollBar:vertical {{ background: transparent; width: 12px; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; }}
QScrollBar::handle {{ background: {c.edge}; border-radius: 3px; min-height: 28px; min-width: 28px; margin: 3px; }}
QScrollBar::handle:hover {{ background: {c.muted}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
"""
