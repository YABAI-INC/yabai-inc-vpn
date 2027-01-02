"""Small dialogs: files, logins, the connection log and the first-run notice."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, __version__
from ..core import backup, i18n, languages, system, updates
from ..core.background import Background
from ..core.i18n import tr
from ..core.storage import ADDED, LANGUAGES, Storage
from .widgets import label, rename


def save_settings_file(storage: Storage, parent: QWidget) -> None:
    password = ""
    if storage.profiles:
        password, given = QInputDialog.getText(
            parent,
            tr("Save settings to a file…").rstrip("…"),
            tr(
                "To include your VPN profiles, choose a password for the file.\nLeave it empty "
                "to save everything else."
            ),
            QLineEdit.EchoMode.Password,
        )
        if not given:
            return
    save_text(parent, backup.FILE, backup.pack(storage, password))


def load_settings_file(storage: Storage, parent: QWidget) -> bool:
    title = tr("Load settings from a file…").rstrip("…")
    path, _ = QFileDialog.getOpenFileName(parent, title, "", "(*.json)")
    if not path:
        return False
    try:
        with open(path, encoding="utf-8") as file:
            text = file.read(backup.LIMIT)
        password = ""
        if backup.has_profiles(text):
            password, given = QInputDialog.getText(
                parent,
                title,
                tr(
                    "The password for the VPN profiles in this file.\nLeave it empty to load everything else."
                ),
                QLineEdit.EchoMode.Password,
            )
            if not given:
                return False
        backup.unpack(storage, text, password)
    except (OSError, UnicodeDecodeError, backup.BackupError) as error:
        QMessageBox.warning(
            parent, title, tr(str(error) if isinstance(error, backup.BackupError) else backup.UNREADABLE)
        )
        return False
    return True


class LoginDialog(QDialog):
    """Asks for the user name and password that some profiles need."""

    def __init__(self, names: list[str], parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle(tr("Import VPN profiles…").rstrip("…"))
        self.setMinimumWidth(420)
        self.username, self.password = QLineEdit(), QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        form = QFormLayout(self)
        form.setContentsMargins(18, 18, 18, 18)
        form.setVerticalSpacing(12)
        shown = ", ".join(names[:5]) + (" …" if len(names) > 5 else "")
        form.addRow(label(shown, "cardTitle", wrap=True))
        form.addRow(
            label(
                tr(
                    "These profiles need a user name and password. Many VPN services use separate ones "
                    "for OpenVPN, so check the page where you got the files."
                ),
                wrap=True,
            )
        )
        form.addRow(label(tr("User name")), self.username)
        form.addRow(label(tr("Password")), self.password)
        form.addRow(
            label(
                tr("They are encrypted and can only be read by this Windows user.")
                if system.WINDOWS
                else tr("They are saved in a folder that only you can read."),
                "muted",
                wrap=True,
            )
        )
        buttons = QDialogButtonBox()
        save = buttons.addButton(tr("Save"), QDialogButtonBox.ButtonRole.AcceptRole)
        rename(save, "primary")
        buttons.addButton(tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


class LanguagesDialog(QDialog):
    """Further languages to add. ``added`` is the last one the user took."""

    def __init__(self, storage: Storage, parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle(tr("Get more languages…").rstrip("…"))
        self.setMinimumSize(420, 360)
        self._storage = storage
        self.added = ""
        self._offered: dict[str, str] = {}
        self.buttons: dict[str, QPushButton] = {}
        self.about = label(
            tr("These languages are downloaded from this project's page on GitHub."), "muted", wrap=True
        )
        self.state = label(wrap=True)
        self.again = QPushButton(tr("Try again"))
        self.again.clicked.connect(self._load)
        self._area = QScrollArea()
        self._area.setFrameShape(QFrame.Shape.NoFrame)
        self._area.setWidgetResizable(True)
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        layout.addWidget(self.about)
        layout.addWidget(self.state)
        layout.addWidget(self.again, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self._area, 1)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        self._load()

    def _load(self) -> None:
        self._show(tr("Loading languages…"))
        Background(lambda _: languages.available(), self._found, self._failed)

    def _found(self, offered: dict[str, str]) -> None:
        self._offered = offered
        self._show("" if offered else tr("No more languages are available yet."))

    def _failed(self, _) -> None:
        self._show(
            tr("The languages could not be loaded. Check your internet connection and try again."),
            failed=True,
        )

    def _show(self, state: str = "", failed: bool = False) -> None:
        self.state.setText(state)
        self.state.setVisible(bool(state))
        self.again.setVisible(failed)
        page = QWidget()
        grid = QGridLayout(page)
        grid.setContentsMargins(0, 0, 8, 0)
        grid.setColumnStretch(0, 1)
        self.buttons = {}
        # Those the user has can be removed without the internet, too.
        names = {**self._offered, **{code: LANGUAGES[code] for code in ADDED}}
        for row, (code, name) in enumerate(sorted(names.items(), key=lambda item: item[1])):
            button = QPushButton(tr("Remove") if code in ADDED else tr("Add"))
            button.setAccessibleName(f"{button.text()}: {name}")
            button.clicked.connect(lambda _, c=code: self._remove(c) if c in ADDED else self._add(c))
            if code in ADDED and code in (self._storage.settings.language, i18n.language()):
                button.setEnabled(False)
                button.setToolTip(tr("This language is in use."))
            grid.addWidget(label(name), row, 0)
            grid.addWidget(button, row, 1)
            self.buttons[code] = button
        grid.setRowStretch(len(names), 1)
        page.setAutoFillBackground(False)
        self._area.setWidget(page)
        self._area.viewport().setAutoFillBackground(False)

    def _add(self, code: str) -> None:
        def done(_) -> None:
            self.added = code
            self._show()

        self._show(tr("Loading languages…"))
        for button in self.buttons.values():
            button.setEnabled(False)
        Background(lambda _: languages.add(self._storage, code, self._offered[code]), done, self._failed)

    def _remove(self, code: str) -> None:
        try:
            languages.remove(code)
        except OSError:
            return  # It is still there, and still listed.
        self.added = "" if self.added == code else self.added
        self._show()


class AboutDialog(QDialog):
    """What this app is, and whether there is a newer version. Accepted if the user wants that one."""

    def __init__(
        self, release: updates.Release | None, found: Callable[[updates.Release], None], parent: QWidget
    ):
        super().__init__(parent)
        self.setWindowTitle(tr("About"))
        self._found_one = found
        icon = QLabel()
        icon.setPixmap(parent.windowIcon().pixmap(56, 56))
        text = label(
            f"<b>{APP_NAME} {__version__}</b><p>"
            + tr(
                "A simple way to use the free volunteer servers of the VPN Gate academic project. "
                "Not affiliated with VPN Gate, OpenVPN or any streaming service."
            )
            + '</p><p><a href="https://www.vpngate.net/">vpngate.net</a></p>',
            wrap=True,
        )
        text.setTextFormat(Qt.TextFormat.RichText)  # All of it is our own.
        text.setOpenExternalLinks(True)
        text.setMinimumWidth(340)
        self.state = label(wrap=True)
        self.look = QPushButton(tr("Check for updates"))
        self.look.clicked.connect(self._look)
        self.update_now = QPushButton(tr("Update now"))
        rename(self.update_now, "primary")
        self.update_now.clicked.connect(self.accept)
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.reject)
        top = QHBoxLayout()
        top.setSpacing(16)
        top.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        top.addWidget(text, 1)
        buttons = QHBoxLayout()
        buttons.addWidget(self.look)
        buttons.addStretch(1)
        buttons.addWidget(self.update_now)
        buttons.addWidget(close)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        layout.addLayout(top)
        layout.addWidget(self.state)
        layout.addLayout(buttons)
        self._show(release)

    def _show(self, release: updates.Release | None, text: str = "") -> None:
        if release:
            text = tr("Version {version} is available", version=release.version)
        self.state.setText(text)
        self.state.setVisible(bool(text))
        self.update_now.setVisible(bool(release))
        self.look.setEnabled(True)

    def _look(self) -> None:
        self._show(None, tr("Checking for updates…"))
        self.look.setEnabled(False)
        Background(
            lambda _: updates.look(), self._looked, lambda _: self._show(None, tr(updates.NOT_CHECKED))
        )

    def _looked(self, release: updates.Release | None) -> None:
        if release:
            self._found_one(release)  # The main window shows it, too.
        self._show(release, tr("You have the newest version."))


class LogDialog(QDialog):
    def __init__(self, lines: deque[str], parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle(tr("Connection log"))
        self.resize(820, 460)
        text = QPlainTextEdit("\n".join(lines) or tr("Nothing has been logged yet."))
        text.setReadOnly(True)
        save = QPushButton(tr("Save to a file…"))
        save.clicked.connect(lambda: save_text(self, "connection-log.txt", text.toPlainText()))
        layout = QVBoxLayout(self)
        layout.addWidget(text)
        layout.addWidget(save)


def save_text(parent: QWidget, name: str, text: str) -> None:
    path, _ = QFileDialog.getSaveFileName(parent, tr("Save"), name)
    if path:
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as file:
                file.write(text)
        except OSError as error:
            QMessageBox.warning(parent, tr("Save"), str(error))


def confirm_tor(parent: QWidget) -> bool:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle("Tor")
    box.setText(tr("Tor is only for browsing. It is not a VPN."))
    box.setInformativeText(
        tr(
            "Only the browser window that this app opens goes through Tor. Your other windows, apps "
            "and games keep using your normal connection and show your real address.\n\nTor is slow, "
            "and most streaming services refuse it."
        )
    )
    accept = box.addButton(tr("Turn on"), QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole))
    box.exec()
    return box.clickedButton() is accept


def confirm_driver(parent: QWidget) -> bool:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(tr("Choose which apps use the VPN"))
    box.setText(tr("This needs a driver."))
    box.setInformativeText(
        tr(
            "It was made and signed by Mullvad, another VPN service, and is downloaded when you save "
            "the settings. It runs only while you are connected, and you can remove it here at any "
            "time."
        )
    )
    accept = box.addButton(tr("Install it"), QMessageBox.ButtonRole.AcceptRole)
    box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
    box.exec()
    return box.clickedButton() is accept


def show_notice(storage: Storage, parent: QWidget) -> bool:
    """Explain, once, whose servers these are. False if the user declines."""
    if storage.settings.notice_accepted:
        return True
    box = QMessageBox(parent)
    box.setWindowTitle(tr("Welcome to {app}", app=APP_NAME))
    box.setText(tr("These servers are run by volunteers."))
    box.setInformativeText(
        tr(
            "They let you see the internet as it looks in another country. The people running them "
            "can see which sites you visit, and many keep logs.\n\nDo not use them for anything "
            "private, and follow the law where you live."
        )
    )
    accept = box.addButton(tr("I understand"), QMessageBox.ButtonRole.AcceptRole)
    box.addButton(tr("Quit"), QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is not accept:
        return False
    storage.settings.notice_accepted = True
    storage.save_settings()
    return True
