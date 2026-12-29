"""Which servers a member of a streaming service has really seen working.

Some services refuse VPNs only once somebody is signed in, so a test without an account cannot
tell. The user can sign in for exact tests; the best few servers are then checked with that
session, one after another. What was found is kept here by the address websites see, and may be
shared through the list on Cloudflare, so that others profit without an account.

A service may be stricter with some of its users than with others. That one of the less strict
sees everything helps nobody else, so such answers are only shared once the same session has
been refused somewhere that looks fine without an account.

Which servers are refused differs even between the profiles of one account. With profile cycling
the user chooses several, and a server is good if it works with one of them. What was seen is
therefore kept for each profile. Only the main one, which is asked first, tells the shared list.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace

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
TRY_AGAIN = 2 * 60  # The same after it did not answer.
SEND_WITHIN = 6 * 3600  # What it did not take is sent with the next test, if that comes soon.
MOST_SENT = 40  # At once.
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

    cookies: dict[str, str] = field(default_factory=dict)  # Of the main profile.
    profile: str = ""  # Its name, to show it.
    strict: float = 0  # When it was last refused where visitors are not.
    ended: bool = False  # The service has forgotten the session.
    number: str = ""  # Of the main profile, as the service calls it.
    profiles: dict[str, str] = field(default_factory=dict)  # All names, by number.
    cycling: bool = False  # Try the chosen profiles one after another.
    chosen: list[str] = field(default_factory=list)  # Their numbers.
    sessions: dict[str, dict[str, str]] = field(default_factory=dict)  # Cookies of the others.

    def session(self, number: str) -> dict[str, str] | None:
        return self.cookies if number == self.number else self.sessions.get(number)

    def asked(self) -> list[str]:
        """The profiles that count, the main one first."""
        others = (
            [number for number in self.chosen if number != self.number and number in self.sessions]
            if self.cycling
            else []
        )
        return [self.number, *others]

    def name(self, number: str) -> str:
        return self.profiles.get(number) or (self.profile if number == self.number else "?")


def _account(data: dict) -> Account:
    """From what was saved, perhaps by a version that knew only one profile."""

    def texts(found: object) -> dict[str, str]:
        return {str(k): str(v) for k, v in found.items()} if isinstance(found, dict) else {}

    cookies, sessions, chosen = texts(data["cookies"]), data.get("sessions"), data.get("chosen")
    return Account(
        cookies,
        str(data.get("profile", "")),
        float(data.get("strict") or 0),
        bool(data.get("ended")),
        str(data.get("number") or netflix.profile_of(cookies)),
        texts(data.get("profiles")),
        bool(data.get("cycling")),
        [str(number) for number in chosen] if isinstance(chosen, list) else [],
        {str(k): texts(v) for k, v in sessions.items()} if isinstance(sessions, dict) else {},
    )


def _list_url() -> str:
    return (system.override("YABAI_LIST") or LIST_URL).rstrip("/")


class Confirmed:
    """Used from the interface and from tests in the background. Entries are only ever replaced
    as a whole, so both may."""

    def __init__(self, storage: Storage):
        self._storage = storage
        self.own: dict[tuple[str, str, str], Check] = {}  # By service, address and profile.
        self.shared: dict[tuple[str, str], Check] = {}
        self._next_look = 0.0
        self._unsent: dict[tuple[str, str], Check] = {}  # The list did not answer.
        self._found: dict[tuple[str, str], bool] = {}  # Not shared yet.
        self._unsaved = False
        self.checking = False  # A test is using the account right now.
        self.accounts: dict[str, Account] = {}
        for name, data in (storage.load_accounts() or {}).items():
            if name in SERVICES and isinstance(data, dict) and isinstance(data.get("cookies"), dict):
                self.accounts[name] = _account(data)
        for item in storage.load_checks():
            try:
                service, address, works, moment, *profile = item
                check = Check(bool(works), float(moment))
            except (TypeError, ValueError):
                continue
            if check.counts:  # Up to version 1.1.1 there was one profile, which was not named.
                account = self.accounts.get(str(service))
                number = profile[0] if profile else account.number if account else ""
                self.own[str(service), str(address), str(number)] = check

    # -- the account ------------------------------------------------------------------------

    @property
    def allowed(self) -> bool:
        """The user can turn off that accounts are used, and stays signed in."""
        return self._storage.settings.use_account

    def account(self, service: str) -> Account | None:
        """One that may be used now."""
        return self.signed(service) if self.allowed else None

    def signed(self, service: str) -> Account | None:
        """One that could be used."""
        found = self.accounts.get(service)
        return found if found and not found.ended else None

    def _profiles(self, service: str) -> list[str]:
        """Those that count. Without them, only what others saw does."""
        account = self.accounts.get(service) if self.allowed else None
        return account.asked() if account else [""]

    def signed_in(
        self, service: str, cookies: dict[str, str], profile: str, profiles: dict[str, str] | None = None
    ) -> None:
        self.accounts[service] = Account(
            cookies, profile, number=netflix.profile_of(cookies), profiles=profiles or {}
        )
        # It may be another account.
        self.own = {key: check for key, check in self.own.items() if key[0] != service}
        self.save()

    def use_profiles(
        self, service: str, chosen: list[str], cycling: bool, sessions: dict[str, dict[str, str]]
    ) -> None:
        """Watch with the ``chosen`` profiles, or without ``cycling`` with the first of them.
        ``sessions`` has the cookies of all of them. The main profile stays if it is there."""
        before = self.accounts[service]
        main = before.number if cycling and before.number in chosen else chosen[0]
        known = {**before.sessions, before.number: before.cookies, **sessions}
        self.accounts[service] = replace(
            before,
            cookies=known.pop(main),
            number=main,
            profile=before.name(main),
            strict=before.strict if main == before.number else 0,
            cycling=cycling,
            chosen=list(chosen) if cycling else before.chosen,
            sessions=known,
        )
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
        own, shared = self.own_sees(service, address), self.shared.get((service, address))
        if own is not None or not shared or not shared.counts:
            return own
        # That somebody else was refused does not mean that all of several profiles are.
        return shared.works if shared.works or len(self._profiles(service)) == 1 else None

    def _each(self, service: str, address: str) -> dict[str, bool | None]:
        """What each profile that counts saw there."""
        checks = {number: self.own.get((service, address, number)) for number in self._profiles(service)}
        return {number: check.works if check and check.counts else None for number, check in checks.items()}

    def own_sees(self, service: str, address: str) -> bool | None:
        """Whether one of the profiles works. None: not known for all."""
        seen = self._each(service, address).values()
        return True if True in seen else None if None in seen else False

    def settled(self, service: str, address: str) -> bool:
        """Whether there is nothing to ask. With several profiles, that it works for somebody
        else does not say with which of them."""
        if len(self._profiles(service)) == 1:
            return self.look(service, address) is not None
        if not self._storage.settings.first_profile_only:
            return not self.to_ask(service, address)
        return self.own_sees(service, address) is not None

    def to_ask(self, service: str, address: str) -> list[str]:
        """The profiles that have not seen this address yet, in the order to try them."""
        return [number for number, works in self._each(service, address).items() if works is None]

    def seen_by(self, service: str, address: str) -> list[tuple[str, bool | None]]:
        """With profile cycling: the name of each profile, and whether this address works with
        it. Empty if none was asked."""
        account = self.accounts.get(service) if self.allowed else None
        if not account or not account.cycling or not address:
            return []
        seen = self._each(service, address)
        return (
            [(account.name(number), works) for number, works in seen.items()]
            if any(works is not None for works in seen.values())
            else []
        )

    def apply(self, service: str, address: str, status: str) -> str:
        """What a test without an account found, corrected by what is known. That test has the
        last word when it says no: whatever is refused to everybody is refused to members."""
        if address and status == netflix.ORIGINALS and self.look(service, address):
            self.shared.pop((service, address), None)
            self.own = {key: check for key, check in list(self.own.items()) if key[:2] != (service, address)}
            self._unsaved = True
            self._found[service, address] = False  # Whoever counted on it should hear of this.
        known = self.look(service, address) if address and status == netflix.FULL else None
        return status if known is None else netflix.CONFIRMED if known else netflix.ORIGINALS

    def over_connection(
        self, service: str, address: str, status: str, still_there: Callable[[], bool]
    ) -> str:
        """The same as ``apply``. If the user wants that, the account is asked over the current
        connection, which may have ended meanwhile, so ``still_there`` says whether the answer is
        about it. All profiles that count are asked, to show which of them work here."""
        # Usually not: a test has just asked, and each question more is a risk for the account.
        wanted = self._storage.settings.account_on_connect
        account = self.account(service) if wanted else None
        if account and address and status == netflix.FULL:
            numbers = account.asked()
            try:
                with ThreadPoolExecutor(len(numbers)) as pool:  # Each answer takes some seconds.
                    sees = list(pool.map(netflix.member, map(account.session, numbers)))
            except netflix.SignedOut:
                self.ended(service)
                sees = []
            if any(each is not None for each in sees) and still_there():
                for number, each in zip(numbers, sees):
                    if each is not None:
                        self.learn(service, address, each, number)
                self.finish()
        return self.apply(service, address, status)

    def learn(self, service: str, address: str, works: bool, number: str | None = None) -> None:
        """``number`` is the profile that saw it, if not the main one."""
        account = self.accounts.get(service)
        main = account.number if account else ""
        self.own[service, address, main if number is None else number] = Check(works, time.time())
        self._unsaved = True  # Also what only another profile saw.
        if number not in (None, main):
            return
        self._found[service, address] = works
        if account and not works:
            account.strict = time.time()

    def left_today(self, service: str, at_once: int) -> int:
        """How many more servers may be checked with the account, so that somebody who tests all
        day does not stand out."""
        done = {
            key[1] for key, check in list(self.own.items()) if key[0] == service and younger(check.time, DAY)
        }
        return max(0, TESTS_A_DAY * at_once - len(done))

    def finish(self) -> None:
        """After a test. Takes a moment, as it tells the list."""
        found, self._found = self._found, {}
        if self._unsaved:
            self._unsaved = False
            self.save()
        waiting = {key: check for key, check in self._unsent.items() if younger(check.time, SEND_WITHIN)}
        self._unsent = {}
        waiting.update({key: Check(works, time.time()) for key, works in found.items()})
        if waiting and not self._share({key: check.works for key, check in waiting.items()}):
            self._unsent = waiting

    def save(self) -> None:
        self._storage.save_checks(
            [
                [service, address, check.works, check.time, number]
                for (service, address, number), check in list(self.own.items())
                if check.counts
            ]
        )
        self._storage.save_accounts({name: asdict(item) for name, item in self.accounts.items()})

    # -- the shared list --------------------------------------------------------------------

    def fetch(self) -> None:
        """Ask the list what others found. Without an answer, what was known stays."""
        if not _list_url() or time.monotonic() < self._next_look:
            return
        self._next_look = time.monotonic() + TRY_AGAIN  # Or a list that hangs would delay each test.
        try:
            page = web.get(_list_url() + "/v1/checks", timeout=6, limit=2_000_000)
            found = json.loads(page.text)["checks"] if page.status == 200 else None
        except (web.WebError, ValueError, KeyError, TypeError) as error:
            log.info("The list of confirmed servers: %s", error)
            return
        if not isinstance(found, list):  # An error, or a page of somebody in between.
            log.info("The list of confirmed servers answered %s without a list", page.status)
            return
        self._next_look = time.monotonic() + ASK_AGAIN
        shared = {}
        for item in found[:MOST]:
            try:
                service, address, works, age = item
                address = str(ipaddress.IPv4Address(address))
                if service in SERVICES and works in (0, 1) and type(age) is int and age >= 0:
                    shared[service, address] = Check(bool(works), time.time() - age)
            except (TypeError, ValueError):
                continue  # Whoever runs the list, or changed it, may have sent anything.
        self.shared = shared

    def _share(self, found: dict[tuple[str, str], bool]) -> bool:
        """Tell the list. It gets addresses of servers and nothing about the user. False: later."""
        sent = [
            {"service": service, "ip": address, "works": works}
            for (service, address), works in found.items()
            if not works or service in self.accounts and younger(self.accounts[service].strict, STRICT_FOR)
        ][-MOST_SENT:]
        if not sent or not _list_url() or not self._storage.settings.share_checks:
            return True
        try:
            page = web.get(
                _list_url() + "/v1/checks",
                {"Content-Type": "application/json"},
                data=json.dumps({"checks": sent}).encode(),
                method="POST",
                timeout=8,
                follow=False,
                limit=10_000,
            )
            log.info("Shared %d confirmed servers: %s", len(sent), page.status)
            return page.status != 429 and page.status < 500
        except web.WebError as error:
            log.info("The list of confirmed servers: %s", error)
            return False
