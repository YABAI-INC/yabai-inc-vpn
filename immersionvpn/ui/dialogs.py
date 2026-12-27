"""Small dialogs: files, logins, the connection log and the first-run notice."""
from __future__ import annotations

from collections import deque

from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QInputDialog, QLineEdit, QMessageBox,
    QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from .. import APP_NAME
from ..core import backup, system
from ..core.i18n import tr
from ..core.storage import Storage
from .widgets import label, rename




def save_settings_file(storage: Storage, parent: QWidget) -> None:
    password = ""
    if storage.profiles:
        password, given = QInputDialog.getText(
            parent, tr("Save settings to a file…").rstrip("…"), tr(
                "To include your VPN profiles, choose a password for the file.\n"
                "Leave it empty to save everything except them."), QLineEdit.EchoMode.Password)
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
                parent, title, tr("The password for the VPN profiles in this file.\n"
                                  "Leave it empty to load everything except them."),
                QLineEdit.EchoMode.Password)
            if not given:
                return False
        backup.unpack(storage, text, password)
    except (OSError, UnicodeDecodeError, backup.BackupError) as error:
        QMessageBox.warning(parent, title, tr(str(error) if isinstance(
            error, backup.BackupError) else backup.UNREADABLE))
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
        form.addRow(label(tr(
            "These profiles need a user name and password. Many VPN services give you special ones "
            "for OpenVPN, so look on the page where you got the files."), wrap=True))
        form.addRow(label(tr("User name")), self.username)
        form.addRow(label(tr("Password")), self.password)
        form.addRow(label(tr("They are saved encrypted, for this Windows user only.")
                          if system.WINDOWS else tr("Only you can read where they are saved."),
                          "muted", wrap=True))
        buttons = QDialogButtonBox()
        save = buttons.addButton(tr("Save"), QDialogButtonBox.ButtonRole.AcceptRole)
        rename(save, "primary")
        buttons.addButton(tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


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
    box.setInformativeText(tr(
        "Only the browser window that this app opens goes through Tor. Your other windows, apps "
        "and games keep using your normal connection and show your real address.\n\nTor is slow, "
        "and most streaming services refuse it."))
    accept = box.addButton(tr("Turn on"), QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole))
    box.exec()
    return box.clickedButton() is accept


def confirm_driver(parent: QWidget) -> bool:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(tr("Choose which apps use the VPN"))
    box.setText(tr("This needs a driver."))
    box.setInformativeText(tr(
        "It was made and signed by Mullvad, another VPN service, and is downloaded when you save "
        "the settings. It only runs while you are connected, and you can remove it here at any "
        "time."))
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
    box.setInformativeText(tr(
        "They let you see the internet as it looks in another country. The people running them "
        "can see which sites you visit, and many keep logs.\n\nDo not use them for anything "
        "private, and follow the law where you live."))
    accept = box.addButton(tr("I understand"), QMessageBox.ButtonRole.AcceptRole)
    box.addButton(tr("Quit"), QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is not accept:
        return False
    storage.settings.notice_accepted = True
    storage.save_settings()
    return True
