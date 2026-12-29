"""Signing in to a streaming service, so that the best servers can be checked with the account,
and choosing with which of its profiles."""

from __future__ import annotations

import logging
import threading

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME
from ..core import web
from ..core.background import Background, ignore
from ..core.i18n import N_, tr
from ..core.storage import Settings, Storage
from ..finding import netflix, signin
from ..finding.confirmed import Confirmed
from . import theme
from .widgets import Spinner, StayingMenu, color, label

log = logging.getLogger(__name__)

_NO_PROFILES = N_("Netflix did not show your profiles. Try again in a moment.")
_NOT_ENTERED = N_(
    "Netflix did not open this profile. If it is locked with a PIN, choose another one, or remove the lock."
)


class AccuracyDialog(QDialog):
    """Explains, signs in, and asks for the profile. Accepted once the account can be used."""

    def __init__(self, storage: Storage, confirmed: Confirmed, parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle(tr("Increase test accuracy"))
        self.setFixedWidth(500)
        self._storage, self._confirmed = storage, confirmed
        self._cancel = threading.Event()
        self._cookies: dict[str, str] = {}
        self._profiles: dict[str, str] = {}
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
        title = label(tr("Servers to check with your account (maximum)"), wrap=True)
        self.checks.setAccessibleName(title.text())
        line.addWidget(title, 1)
        line.addWidget(self.checks)
        self.share = QCheckBox(tr("Share the results with other users"))
        self.share.setChecked(settings.share_checks)
        return self._page(
            label(
                tr(
                    "Netflix refuses many VPN servers only once you are signed in. The usual "
                    "tests run without an account, so they cannot detect this. If you sign in, "
                    "the app also checks the best servers with your account."
                ),
                wrap=True,
            ),
            label(
                tr(
                    "You sign in on Netflix's own page, in a separate browser window. The app "
                    "does not read your password. It stores the session on this computer, where "
                    "only you can read it. You can sign out in the settings."
                ),
                "muted",
                wrap=True,
            ),
            label(
                tr(
                    "Use at your own risk: Netflix's terms do not allow automated access, and "
                    "Netflix may suspend your account. It does not say how many checks are too "
                    "many, so a low number is safer."
                ),
                wrap=True,
            ),
            number,
            self.share,
            label(
                tr(
                    "Only the servers' addresses and whether they work are shared, nothing "
                    "about you or your account."
                ),
                "muted",
                wrap=True,
            ),
        )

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
            label(
                tr("Netflix refuses more servers to some profiles than to others, even within one account."),
                "muted",
                wrap=True,
            ),
            self.profile,
        )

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
            self._profiles = profiles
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
                self.profile.setCurrentIndex(max(0, self.profile.findData(netflix.profile_of(self._cookies))))
                self._show(2)
                self.activateWindow()  # The browser was in front.

        Background(
            work,
            signed_in,
            lambda error: self._failed(
                0, str(error) if isinstance(error, signin.SignInError) else _NO_PROFILES
            ),
        )

    def _enter(self, number: str, name: str) -> None:
        self._busy(tr("Opening the profile…"))

        def entered(cookies) -> None:
            if not self._cancel.is_set():
                self._confirmed.signed_in("netflix", cookies, name, self._profiles)
                self.accept()

        Background(
            lambda _: netflix.enter(self._cookies, number),
            entered,
            lambda error: self._failed(2 if self.profile.count() else 0, _NOT_ENTERED),
        )

    def _failed(self, page: int, problem: str) -> None:
        if not self._cancel.is_set():
            self._show(page, problem)

    def done(self, result: int) -> None:
        self._cancel.set()  # Closes the browser window, if it is still open.
        super().done(result)


class ProfileMenu(QPushButton):
    """Says which Netflix profile the servers are checked with, and opens a list to choose
    another one, or several to try in turn. A choice counts once the list is closed, because
    each one means new questions to Netflix."""

    changed = pyqtSignal()

    def __init__(self, confirmed: Confirmed):
        super().__init__(objectName="filter")
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._confirmed = confirmed
        self._cycling, self._ticked = False, []
        self._busy = self._asked = False
        self.items: dict[str, object] = {}
        self.again = None  # The item that refreshes the list, once there is one.
        self.list = StayingMenu(self)
        self.list.setToolTipsVisible(True)
        self.list.aboutToShow.connect(self._open)
        self.list.aboutToHide.connect(self._closed)
        self.setMenu(self.list)
        self.show_account()

    def show_account(self) -> None:
        """Bring the button up to date."""
        account = self._confirmed.signed("netflix")
        if not account:
            return
        names = [account.name(number) for number in account.asked()]
        if self._busy:
            text = tr("Opening the profile…")
        elif account.cycling:
            text = tr(
                "Netflix profiles: {n} of {total}", n=len(names), total=max(len(names), len(account.profiles))
            )
        else:
            name = names[0] if len(names[0]) <= 18 else names[0][:17] + "…"
            text = tr("Netflix profile: {name}", name=name)
        self.setText(text.replace("&", "&&") + " ▾")
        self.setToolTip(", ".join(names))
        self.setEnabled(not self._busy)

    def _open(self) -> None:
        account = self._confirmed.signed("netflix")
        if not account:
            return
        self._cycling = account.cycling
        self._ticked = account.asked()
        self._fill()
        if not account.profiles:  # Signed in with an earlier version.
            self._refresh()

    def _refresh(self) -> None:
        """Ask Netflix for the profiles again. The user may have made another one."""
        account = self._confirmed.signed("netflix")
        if not account or self._asked:
            return
        self._asked, before = True, account.profiles
        if self.again:
            self.again.setText(tr("Loading your profiles…"))
            self.again.setEnabled(False)
        else:
            self._fill()

        def found(profiles: dict[str, str]) -> None:
            self._asked = False
            now = self._confirmed.signed("netflix")
            if profiles and now and now.profiles is before:  # Not another account meanwhile.
                now.profiles = profiles
                self._confirmed.save()
                self._ticked = [number for number in self._ticked if number in profiles]
            self._fill("" if profiles else _NO_PROFILES)
            self.show_account()

        Background(lambda _: netflix.profiles(account.cookies), found, lambda error: found({}))

    def _fill(self, problem: str = "") -> None:
        account = self._confirmed.signed("netflix")
        self.list.clear()
        self.cycle = self.all = self.again = None
        self.items = {}
        if not account:
            return
        if not account.profiles:
            self.list.addAction(tr("Loading your profiles…") if self._asked else tr(_NO_PROFILES)).setEnabled(
                False
            )
            return
        if len(account.profiles) > 1:
            self.cycle = self.list.addAction(tr("Profile cycling"))
            self.cycle.setCheckable(True)
            self.cycle.setChecked(self._cycling)
            self.cycle.setToolTip(
                tr(
                    "If Netflix refuses one profile on a server, the next one is tried. Each "
                    "additional profile sends more requests to Netflix from your account."
                )
            )
            self.cycle.triggered.connect(self._cycle)
            self.list.addSeparator()
        self.all = self.list.addAction("")
        self.all.setData(True)  # The menu stays open.
        self.all.triggered.connect(self._tick_all)
        for number, name in account.profiles.items():
            item = self.list.addAction(name.replace("&", "&&"))
            item.setCheckable(True)
            item.triggered.connect(lambda on, n=number: self._tick(n, on))
            self.items[number] = item
        self.list.addSeparator()
        if problem:
            self.list.addAction(tr(problem)).setEnabled(False)
        self.again = self.list.addAction(tr("Refresh the list"))
        self.again.setData(True)
        self.again.triggered.connect(self._refresh)
        self._show_ticks()

    def _show_ticks(self) -> None:
        for number, item in self.items.items():
            item.setChecked(number in self._ticked)
        self.all.setVisible(self._cycling)
        self.all.setText(tr("Deselect all") if len(self._ticked) >= len(self.items) else tr("Select all"))

    def _cycle(self, on: bool) -> None:
        account = self._confirmed.signed("netflix")
        self._cycling = on
        if account:
            before = [number for number in account.chosen if number in self.items]
            self._ticked = (before or list(self.items)) if on else [account.number]
        self._show_ticks()

    def _tick_all(self) -> None:
        self._ticked = [] if len(self._ticked) >= len(self.items) else list(self.items)
        self._show_ticks()

    def _tick(self, number: str, on: bool) -> None:
        if not self._cycling:
            self._ticked = [number]
        elif on:
            self._ticked.append(number)
        else:
            self._ticked.remove(number)
        self._show_ticks()
        if not self._cycling:
            self.list.close()

    def _closed(self) -> None:
        account = self._confirmed.signed("netflix")
        # In the order of the list. With none ticked, everything stays as it was.
        chosen = [number for number in self.items if number in self._ticked]
        if (
            not account
            or not chosen
            or self._busy
            or (self._cycling == account.cycling and set(chosen) == set(account.asked()))
        ):
            return
        cycling, profiles = self._cycling, dict(account.profiles)

        def enter(_) -> dict[str, dict[str, str]]:
            sessions = {}
            for number in chosen:
                try:
                    sessions[number] = account.session(number) or netflix.enter(account.cookies, number)
                except web.WebError as error:
                    log.info("A profile could not be opened: %s", error)
            return sessions

        def entered(sessions) -> None:
            self._busy = False
            if self._confirmed.signed("netflix") is account:  # Not signed out meanwhile.
                if sessions:
                    self._confirmed.use_profiles("netflix", list(sessions), cycling, sessions)
                    self.changed.emit()
                if missing := [profiles[number] for number in chosen if number not in sessions]:
                    QMessageBox.warning(
                        self,
                        APP_NAME,
                        tr(
                            "Netflix could not open: {names}. Profiles locked with a PIN cannot be used.",
                            names=", ".join(missing),
                        ),
                    )
            self.show_account()

        self._busy = True
        self.show_account()
        Background(enter, entered, lambda error: entered({}))


def invitation(confirmed: Confirmed) -> str:
    """What the button for signing in says, or nothing if there is no need for it."""
    if confirmed.account("netflix") or not confirmed.allowed:
        return ""
    return tr("Sign in to Netflix again") if "netflix" in confirmed.accounts else tr("Increase test accuracy")


def sign_out(confirmed: Confirmed) -> None:
    """Forgets the session, and tells Netflix as a browser would. It may accept the old
    session for some minutes more."""
    account = confirmed.accounts.get("netflix")
    confirmed.sign_out("netflix")
    if account and not account.ended:
        Background(lambda _: netflix.sign_out(account.cookies), ignore, ignore)
