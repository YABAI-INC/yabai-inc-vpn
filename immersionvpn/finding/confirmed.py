"""Which servers a member of a streaming service has really seen working.

Some services refuse VPNs only once somebody is signed in, so a test without an account cannot
tell. The user can sign in for exact tests; the best few servers are then checked with that
session, one after another. What was found is kept here by the address websites see, and may be
shared through the list on Cloudflare, so that others profit without an account.

A service may be stricter with some of its users than with others. That one of the less strict
sees everything helps nobody else, so such answers are only shared once the same session has
been refused somewhere that looks fine without an account.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from .. import LIST_URL
from ..core import system, web
from ..core.storage import Storage, younger
from . import netflix

log = logging.getLogger(__name__)

# A server that works may be recognised any day. One that was recognised mostly stays so, but
# the address may be given to somebody else.
DAY = 24 * 3600
WORKS_FOR, REFUSED_FOR = DAY, 3 * DAY
STRICT_FOR = 30 * DAY
TESTS_A_DAY = 5  # With as many checks as the user allows for one test.
ASK_AGAIN = 10 * 60  # Seconds between two looks at the shared list.
MOST = 5000  # Entries that are read from it.
SERVICES = ("netflix",)  # Those that need an account to be sure.


@dataclass(frozen=True)
class Check:
    works: bool
    time: float

    @property
    def counts(self) -> bool:
        return younger(self.time, WORKS_FOR if self.works else REFUSED_FOR)


@dataclass
class Account:
    """A session with a service. Kept encrypted; the password is never known to the app."""
    cookies: dict[str, str] = field(default_factory=dict)
    profile: str = ""  # Its name, to show it.
    strict: float = 0  # When it was last refused where visitors are not.
    ended: bool = False  # The service has forgotten the session.


def _list_url() -> str:
    return (system.override("YABAI_LIST") or LIST_URL).rstrip("/")


class Confirmed:
    """Used from the interface and from tests in the background. Entries are only ever replaced
    as a whole, so both may."""

    def __init__(self, storage: Storage):
        self._storage = storage
        self.own: dict[tuple[str, str], Check] = {}
        self.shared: dict[tuple[str, str], Check] = {}
        self._looked = 0.0
        self._found: dict[tuple[str, str], bool] = {}  # Not saved and shared yet.
        self.checking = False  # A test is using the account right now.
        for item in storage.load_checks():
            try:
                service, address, works, moment = item
                check = Check(bool(works), float(moment))
            except (TypeError, ValueError):
                continue
            if check.counts:
                self.own[str(service), str(address)] = check
        self.accounts: dict[str, Account] = {}
        for name, data in (storage.load_accounts() or {}).items():
            if name in SERVICES and isinstance(data, dict) and isinstance(data.get("cookies"), dict):
                self.accounts[name] = Account(
                    {str(k): str(v) for k, v in data["cookies"].items()},
                    str(data.get("profile", "")), float(data.get("strict") or 0),
                    bool(data.get("ended")))

    # -- the account ------------------------------------------------------------------------

    def account(self, service: str) -> Account | None:
        """One that can be used."""
        found = self.accounts.get(service)
        return found if found and not found.ended else None

    def signed_in(self, service: str, cookies: dict[str, str], profile: str) -> None:
        self.accounts[service] = Account(cookies, profile)
        # What another profile saw says nothing about this one.
        self.own = {key: check for key, check in self.own.items() if key[0] != service}
        self.save()

    def sign_out(self, service: str) -> None:
        self.accounts.pop(service, None)
        self.own = {key: check for key, check in self.own.items() if key[0] != service}
        self.save()

    def ended(self, service: str) -> None:
        log.info("%s does not know the session any more", service)
        if service in self.accounts:
            self.accounts[service].ended = True
            self.save()

    def forget(self) -> None:
        self.own.clear()
        self.save()

    # -- what is known ----------------------------------------------------------------------

    def look(self, service: str, address: str) -> bool | None:
        """Whether this address works for members. None: nobody has looked lately. What the
        user's own account saw counts more than what others say."""
        for known in (self.own, self.shared):
            check = known.get((service, address))
            if check and check.counts:
                return check.works
        return None

    def apply(self, service: str, address: str, status: str) -> str:
        """What a test without an account found, corrected by what is known. That test has the
        last word when it says no: whatever is refused to everybody is refused to members."""
        if address and status == netflix.ORIGINALS and self.look(service, address):
            for known in (self.own, self.shared):
                known.pop((service, address), None)
            self._found[service, address] = False  # Whoever counted on it should hear of this.
        known = self.look(service, address) if address and status == netflix.FULL else None
        return status if known is None else netflix.CONFIRMED if known else netflix.ORIGINALS

    def over_connection(self, service: str, address: str, status: str,
                        still_there: Callable[[], bool]) -> str:
        """The same as ``apply``, with the user's account asked over the current connection. That
        may have ended meanwhile, so ``still_there`` says whether the answer is about it."""
        account = self.account(service)
        if account and address and status == netflix.FULL:
            try:
                sees = netflix.member(account.cookies)
            except netflix.SignedOut:
                self.ended(service)
                sees = None
            if sees is not None and still_there():
                self.learn(service, address, sees)
                self.finish()
        return self.apply(service, address, status)

    def learn(self, service: str, address: str, works: bool) -> None:
        self.own[service, address] = Check(works, time.time())
        self._found[service, address] = works
        account = self.accounts.get(service)
        if account and not works:
            account.strict = time.time()

    def left_today(self, service: str, at_once: int) -> int:
        """How many more servers may be checked with the account, so that somebody who tests all
        day does not stand out."""
        done = sum(key[0] == service and younger(check.time, DAY)
                   for key, check in list(self.own.items()))
        return max(0, TESTS_A_DAY * at_once - done)

    def finish(self) -> None:
        """After a test. Takes a moment, as it tells the list."""
        found, self._found = self._found, {}
        if found:
            self.save()
            self._share(found)

    def save(self) -> None:
        self._storage.save_checks([[*key, check.works, check.time]
                                   for key, check in list(self.own.items()) if check.counts])
        self._storage.save_accounts({
            name: {"cookies": item.cookies, "profile": item.profile, "strict": item.strict,
                   "ended": item.ended} for name, item in self.accounts.items()})

    # -- the shared list --------------------------------------------------------------------

    def fetch(self) -> None:
        """Ask the list what others found. Without an answer, what was known stays."""
        if not _list_url() or time.monotonic() - self._looked < ASK_AGAIN and self._looked:
            return
        try:
            page = web.get(_list_url() + "/v1/checks", timeout=6, limit=2_000_000)
            found = json.loads(page.text)["checks"] if page.status == 200 else None
        except (web.WebError, ValueError, KeyError, TypeError) as error:
            log.info("The list of confirmed servers: %s", error)
            return
        self._looked = time.monotonic()
        shared = {}
        for item in found[:MOST] if isinstance(found, list) else ():
            try:
                service, address, works, age = item
                address = str(ipaddress.IPv4Address(address))
                if service in SERVICES and works in (0, 1) and type(age) is int and age >= 0:
                    shared[service, address] = Check(bool(works), time.time() - age)
            except (TypeError, ValueError):
                continue  # Whoever runs the list, or changed it, may have sent anything.
        self.shared = shared

    def _share(self, found: dict[tuple[str, str], bool]) -> None:
        """Tell the list. It gets addresses of servers and nothing about the user."""
        sent = [{"service": service, "ip": address, "works": works}
                for (service, address), works in found.items()
                if not works or service in self.accounts
                and younger(self.accounts[service].strict, STRICT_FOR)]
        if not sent or not _list_url() or not self._storage.settings.share_checks:
            return
        try:
            page = web.get(_list_url() + "/v1/checks", {"Content-Type": "application/json"},
                           data=json.dumps({"checks": sent}).encode(), method="POST",
                           timeout=8, follow=False, limit=10_000)
            log.info("Shared %d confirmed servers: %s", len(sent), page.status)
        except web.WebError as error:
            log.info("The list of confirmed servers: %s", error)
