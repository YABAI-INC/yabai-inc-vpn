"""What commands and answers are made of: what was typed, and tables of text."""

from __future__ import annotations

import copy
import os
import unicodedata
from collections.abc import Generator, Iterable
from dataclasses import dataclass, fields

from ..core import i18n
from ..core.storage import LANGUAGES, Settings
from ..finding import services, sources
from ..finding.filters import STATUSES, Filters
from ..vpn.config import parse_dns
from . import terminal

# The settings that "settings" shows and changes, and what they mean.
SETTINGS = {
    "language": "Language of the window",
    "theme": "Appearance: computer, light or dark",
    "test_on_start": "Test servers automatically when you choose a country",
    "check_after_connect": "Check streaming services after connecting",
    "check_updates": "Look for a new version when the app starts",
    "on_close": "Closing the window: tray, connected (tray only while connected) or quit",
    "start_with_system": "Start together with the computer",
    "connect_at_start": "Connect when the app starts",
    "test_speed": "Measure the real speed",
    "speed_test_count": "Servers to measure at most",
    "parallel_tests": "Servers to test at once",
    "test_seconds": "Seconds to wait for each server",
    "full_retries": "More tries when a server is full",
    "use_account": "Check servers with your Netflix account. Off keeps you signed in",
    "account_checks": "Servers to check with your Netflix account, at most, in each test",
    "first_profile_only": "With profile cycling, stop at the first Netflix profile that works on a server",
    "account_on_connect": "Also check with your Netflix account after connecting",
    "share_checks": "Share with other users which servers work with Netflix",
    "test_local": "In the advanced view, test all services of the server's country",
    "use_mirrors": "Find more VPN Gate servers through its mirror sites",
    "use_tor": "Offer a browser window through Tor",
    "leak_protection": "Prevent location leaks",
    "reconnect": "If the connection drops, try the next best server",
    "kill_switch": "Block the internet if the VPN drops",
    "fallback_attempts": "Servers to try before giving up",
    "connect_seconds": "Seconds until a try to connect is given up",
    "host_guests": "Hosting: guests at once",
    "host_speed": "Hosting: speed for all guests together, in megabits per second",
    "host_port": "Hosting: the port guests come to; 0 to choose one",
    "dns": "DNS servers inside the VPN, one or two addresses; empty for the usual ones",
}
# What can be typed for some of them, and what is saved then. The first is the usual one.
_CHOICES = {
    "theme": ("appearance", {"computer": "", "light": "light", "dark": "dark"}),
    "on_close": ("choice", {name: name for name in Settings.ON_CLOSE}),
}
_YES, _NO = ("on", "yes", "true", "1"), ("off", "no", "false", "0")


class Refused(Exception):
    """Why a command cannot be done. Told to the user."""


@dataclass
class Say:
    """Progress, which is not part of the answer."""

    text: str


@dataclass
class Show:
    """A part of an answer that goes on."""

    text: str
    data: object


@dataclass
class Ask:
    """Answered with True or False, or a password if it is ``secret``."""

    text: str
    secret: bool = False


Work = Generator[Say | Show | Ask | None, object, object]


# -- text ---------------------------------------------------------------------


def _wide(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(letter) in "WF" else 1 for letter in text)


def table(titles: Iterable[str], rows: Iterable[Iterable[str]]) -> str:
    # A volunteer's text must stay in its cell.
    lines = [[" ".join(str(cell).split()) for cell in line] for line in (titles, *rows)]
    widths = [max(map(_wide, column)) for column in zip(*lines)]
    return "\n".join(
        "  ".join(cell + " " * (width - _wide(cell)) for cell, width in zip(line, widths)).rstrip()
        for line in lines
    )


def pairs(rows: Iterable[tuple[str, object]]) -> str:
    rows = [(name, "" if value is None else str(value)) for name, value in rows]
    wide = max((len(name) for name, _ in rows), default=0)
    return "\n".join(f"{name:<{wide}}  {value}".rstrip() for name, value in rows)


def counted(number: int, thing: str) -> str:
    return f"{number} {thing}{'' if number == 1 else 's'}"


def spell(value: object) -> str:
    return (
        ("on" if value else "off")
        if isinstance(value, bool)
        else ",".join(value)
        if isinstance(value, list)
        else str(value)
    )


# -- understanding what was typed ---------------------------------------------


def country_of(text: str) -> str:
    """The code of a country, by its code or its name in English or the app's language."""
    text = text.strip().casefold()
    english = i18n.load("en")["countries"]
    code = {"uk": "GB", "usa": "US", "korea": "KR"}.get(text, text.upper())
    if code in english:
        return code
    names = [
        (name.casefold(), code)
        for language in {"en", i18n.language()}
        for code, name in i18n.load(language)["countries"].items()
    ]
    for found in (
        {code for name, code in names if name == text},
        {code for name, code in names if len(text) > 2 and text in name},
    ):
        if len(found) == 1:
            return found.pop()
    return ""


def switch(text: str) -> bool:
    if text.lower() in _YES:
        return True
    if text.lower() in _NO:
        return False
    raise Refused(f"“{text}” is neither on nor off.")


def whole_number(text: str, low: int, high: int, name: str) -> int:
    try:
        number = int(text)
    except ValueError:
        number = low - 1
    if not low <= number <= high:
        raise Refused(f"{name} must be a number from {low} to {high}.")
    return number


def one_of(text: str, choices: Iterable[str], what: str) -> str:
    choices = list(choices)
    for choice in choices:
        if choice.casefold() == text.casefold():
            return choice
    raise Refused(f"There is no {what} “{text}”. Choose from: {', '.join(choices)}.")


def setting_value(name: str, text: str) -> object:
    if name not in SETTINGS:
        raise Refused(f"There is no setting “{name}”. “{terminal.NAME} settings” lists them.")
    if name in _CHOICES:
        what, values = _CHOICES[name]
        return values[one_of(text or next(iter(values)), values, what)]
    if name == "language":
        if text.lower() in ("", "computer"):
            return ""
        for code, called in LANGUAGES.items():
            if text.casefold() in (code.casefold(), called.casefold()):
                return code
        raise Refused(
            f"There is no language “{text}”. Choose from: computer, {', '.join(filter(None, LANGUAGES))}."
        )
    if name == "dns":
        try:
            return ", ".join(parse_dns(text))
        except ValueError:
            raise Refused("DNS servers must be one or two addresses such as 8.8.8.8.") from None
    if isinstance(getattr(Settings(), name), bool):
        return switch(text)
    return whole_number(text, *Settings.RANGES[name], name)


def changed_filters(filters: Filters, search: str, changes: list[str]) -> tuple[Filters, str]:
    """``changes`` are such as "min_speed=10" and "countries=JP,KR"."""
    new, known = copy.deepcopy(filters), {each.name for each in fields(Filters)}
    for change in changes:
        name, equals, text = change.partition("=")
        if not equals or name not in {*known, "search"}:
            raise Refused(
                f"“{change}” is not a filter. Write NAME=VALUE, with one of these names: "
                f"{', '.join(sorted({*known, 'search'}))}."
            )
        parts = [part.strip() for part in text.split(",") if part.strip()]
        if name == "search":
            search = text
        elif name == "countries":
            codes = [country_of(part) for part in parts]
            if "" in codes:
                raise Refused(f"There is no country “{parts[codes.index('')]}”.")
            new.countries = codes
        elif name in ("services", "statuses", "sources"):
            choices = {"services": services.ALL, "statuses": STATUSES, "sources": sources.NAMES}[name]
            setattr(new, name, [one_of(part, choices, name) for part in parts])
        elif name == "protocol":
            new.protocol = one_of(text, ("tcp", "udp", "wireguard"), "protocol") if text else ""
        elif isinstance(getattr(new, name), bool):
            setattr(new, name, switch(text or "off"))
        else:
            setattr(new, name, whole_number(text or "0", 0, Filters.LIMITS[name], name))
    return new, search


def free(path: str, force: bool) -> str:
    if os.path.exists(path) and not force:
        raise Refused(f"{path} exists already. Add --force to replace it.")
    return path
