"""Signing in to a streaming service, so that the best servers can be checked with the account."""
from __future__ import annotations

import logging
import threading

from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from ..core.background import Background, ignore
from ..core.i18n import N_, tr
from ..core.storage import Settings, Storage
from ..finding import netflix, signin
from ..finding.confirmed import Confirmed
from . import theme
from .widgets import Spinner, color, label

log = logging.getLogger(__name__)

_NO_PROFILES = N_("Netflix did not show your profiles. Try again in a moment.")
_NOT_ENTERED = N_("Netflix did not open this profile. If it is locked with a PIN, choose another "
                  "one, or remove the lock.")


class AccuracyDialog(QDialog):
    """Explains, signs in, and asks for the profile. Accepted once the account can be used."""

    def __init__(self, storage: Storage, confirmed: Confirmed, parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle(tr("Increase test accuracy"))
        self.setFixedWidth(500)
        self._storage, self._confirmed = storage, confirmed
        self._cancel = threading.Event()
        self._cookies: dict[str, str] = {}
        self.page = 0
        self._pages = self._explain(), self._wait(), self._choose()
        self.problem = label(wrap=True)
        color(self.problem, theme.current.bad)
        self.problem.hide()
        self.go_on = QPushButton(objectName="primary")
        self.go_on.clicked.connect(self._go_on)
        cancel = QPushButton(tr("Cancel"))
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(self.go_on)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)
        for page in self._pages:  # Not in a stack, which would be as high as the highest.
            layout.addWidget(page)
        layout.addWidget(self.problem)
        layout.addLayout(buttons)
        self._show(0)

    @staticmethod
    def _page(*parts: QWidget) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)
        for part in parts:
            column.addWidget(part)
        return page

    def _explain(self) -> QWidget:
        settings = self._storage.settings
        self.checks = QSpinBox()
        self.checks.setRange(*Settings.RANGES["account_checks"])
        self.checks.setValue(settings.account_checks)
        number = QWidget()
        line = QHBoxLayout(number)
        line.setContentsMargins(0, 0, 0, 0)
        title = label(tr("Servers to check with your account, at most"), wrap=True)
        self.checks.setAccessibleName(title.text())
        line.addWidget(title, 1)
        line.addWidget(self.checks)
        self.share = QCheckBox(tr("Share the results with other users"))
        self.share.setChecked(settings.share_checks)
        return self._page(
            label(tr("Netflix refuses many VPN servers only after you sign in. The usual tests run "
                     "without an account, so they cannot see that. If you sign in, the app also "
                     "checks the best servers with your account."), wrap=True),
            label(tr("You sign in on Netflix's own page, in a separate browser window. The app does "
                     "not read your password. It keeps the session on this computer, where only you "
                     "can read it, and you can sign out in the settings."), "muted", wrap=True),
            label(tr("At your own risk: Netflix's terms do not allow automated access, and Netflix "
                     "may put an account on hold. It does not say how many checks are too many, so "
                     "a low number is safer."), wrap=True),
            number, self.share,
            label(tr("Only the servers' addresses and whether they work are shared. Nothing about "
                     "you or your account."), "muted", wrap=True))

    def _wait(self) -> QWidget:
        self.waiting = label(wrap=True)
        line = QWidget()
        row = QHBoxLayout(line)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        row.addWidget(Spinner(20))
        row.addWidget(self.waiting, 1)
        return self._page(line)

    def _choose(self) -> QWidget:
        self.profile = QComboBox()
        self.profile.setAccessibleName(tr("Profile"))
        return self._page(
            label(tr("Which profile do you watch with?"), "cardTitle", wrap=True),
            label(tr("Netflix refuses more servers to some profiles than to others, even within one "
                     "account."), "muted", wrap=True),
            self.profile)

    def _show(self, page: int, problem: str = "") -> None:
        self.page = page
        for number, each in enumerate(self._pages):
            each.setVisible(number == page)
        self.problem.setText(tr(problem) if problem else "")
        self.problem.setVisible(bool(problem))
        self.go_on.setText(tr("Use this profile") if page == 2 else tr("Sign in…"))
        self.go_on.setEnabled(page != 1)
        self.adjustSize()

    def _busy(self, text: str) -> None:
        self.waiting.setText(text)
        self._show(1)

    def _go_on(self) -> None:
        if self.page == 2:
            self._enter(self.profile.currentData(), self.profile.currentText())
            return
        settings = self._storage.settings
        settings.account_checks, settings.share_checks = self.checks.value(), self.share.isChecked()
        self._storage.save_settings()
        self._busy(tr("Sign in to Netflix in the window that opens. It closes by itself."))
        folder, cancel = self._storage.folder / "signin", self._cancel

        def work(_):
            cookies = signin.sign_in(netflix.LOGIN, netflix.INSIDE, netflix.COOKIES, folder, cancel)
            return cookies, netflix.profiles(cookies) if cookies else {}

        def signed_in(found) -> None:
            self._cookies, profiles = found
            if cancel.is_set():
                return
            if not profiles:
                self._show(0, _NO_PROFILES)
            elif len(profiles) == 1:
                self._enter(*next(iter(profiles.items())))
            else:
                self.profile.clear()
                for number, name in profiles.items():
                    self.profile.addItem(name, number)
                self.profile.setCurrentIndex(max(0, self.profile.findData(
                    netflix.profile_of(self._cookies))))
                self._show(2)
                self.activateWindow()  # The browser was in front.

        Background(work, signed_in, lambda error: self._failed(
            0, str(error) if isinstance(error, signin.SignInError) else _NO_PROFILES))

    def _enter(self, number: str, name: str) -> None:
        self._busy(tr("Opening the profile…"))

        def entered(cookies) -> None:
            if not self._cancel.is_set():
                self._confirmed.signed_in("netflix", cookies, name)
                self.accept()

        Background(lambda _: netflix.enter(self._cookies, number), entered,
                   lambda error: self._failed(2 if self.profile.count() else 0, _NOT_ENTERED))

    def _failed(self, page: int, problem: str) -> None:
        if not self._cancel.is_set():
            self._show(page, problem)

    def done(self, result: int) -> None:
        self._cancel.set()  # Closes the browser window, if it is still open.
        super().done(result)


def sign_out(confirmed: Confirmed) -> None:
    """Forgets the session, and tells Netflix as a browser would. It may accept the old
    session for some minutes more."""
    account = confirmed.accounts.get("netflix")
    confirmed.sign_out("netflix")
    if account and not account.ended:
        Background(lambda _: netflix.sign_out(account.cookies), ignore, ignore)
