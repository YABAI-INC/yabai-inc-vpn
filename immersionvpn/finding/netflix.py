"""Find out what Netflix offers at an internet address, and in which country.

This is unofficial. To an address it believes is a VPN, Netflix shows only its
own productions. There are two ways to ask:

- Its public title pages, without an account. They name the country, and give away the
  addresses that are refused to everybody. But most refusals concern only members, and those
  pages then look as if everything was fine: on 2026-12-27, 5 of 13 servers that passed showed
  a signed-in user originals only.
- The question Netflix's own player asks about a title, with the user's session. It was right
  each time it was compared with what the browser showed. The answer depends on the profile,
  too: Netflix is stricter with some than with others in the same account, so the profile has
  to be the one the user watches with. The first time a profile comes from an address, Netflix
  may say yes, and no a second later. So a yes counts only if it is still one after a while.

The pages are large, but both answers are near the start, so reading stops as
soon as they have been seen.
"""
from __future__ import annotations

import asyncio
import html
import json
import re
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

from ..core import web
from ..vpn.tunnel import Tunnel, TunnelError

FULL, ORIGINALS, BLOCKED, ERROR = "full", "originals", "blocked", "error"
CONFIRMED = "confirmed"  # As FULL, but seen by a member. See confirmed.py.

HOST = "www.netflix.com"
ORIGINAL_TITLE = 80018499  # A Netflix test clip, available everywhere.
LICENSED_TITLES = (70143836, 81280792)  # Breaking Bad; LEGO Ninjago

BROWSER = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept-Language": "en",
}
# The notice comes before the main picture ("hero") on a page that has both.
_UNAVAILABLE, _SHOWN = b'data-uia="locally-unavailable"', b'data-uia="hero"'


@dataclass(frozen=True)
class NetflixResult:
    status: str
    region: str = ""
    clip: str = ""  # A trailer on Netflix's own video servers, for a speed test.


@dataclass(frozen=True)
class TitlePage:
    available: bool | None  # None means the page did not say.
    region: str = ""
    clip: str = ""


def _enough(body: bytearray) -> bool:
    return _SHOWN in body or _UNAVAILABLE in body


def read_page(status: int, path: str, body: bytes) -> TitlePage:
    region = re.match(r"/([a-z]{2})(?:-[a-z]{2,4})?/title/", path)
    if not region:
        # Only visitors in the United States stay at an address with no country.
        region = re.search(r'<html[^>]*\blang="[a-z]{2,3}-([A-Z]{2})"',
                           body[:2000].decode("utf-8", "replace"))
    country = region[1].upper() if region else ""
    if status in (403, 404, 451):
        return TitlePage(False, country)
    if status != 200 or not (_SHOWN in body or _UNAVAILABLE in body):
        return TitlePage(None, country)  # A fault or rate limit proves nothing.
    if _UNAVAILABLE in body:
        return TitlePage(False, country)
    clip = re.search(rb'property="og:video" content="(https://[^"]+)"', body)
    return TitlePage(True, country, html.unescape(clip[1].decode("ascii", "ignore")) if clip else "")


def _conclude(licensed: list[bool | None], original: bool | None, region: str) -> NetflixResult:
    if True in licensed:
        return NetflixResult(FULL, region)
    if None in licensed or original is None:
        return NetflixResult(ERROR, region)
    return NetflixResult(ORIGINALS if original else BLOCKED, region)


def check() -> NetflixResult:
    """Check the computer's current internet connection."""
    seen: list[bool | None] = []
    region = ""
    for title in (*LICENSED_TITLES, ORIGINAL_TITLE):
        try:
            page = web.get(f"https://{HOST}/title/{title}", BROWSER, enough=_enough)
        except web.WebError:
            return NetflixResult(ERROR, region)
        found = read_page(page.status, urlsplit(page.url).path, page.body)
        region = region or found.region
        if found.available and title != ORIGINAL_TITLE:
            return NetflixResult(FULL, region)
        seen.append(found.available)
    return _conclude(seen[:-1], seen[-1], region)


async def _open_title(
    tunnel: Tunnel, title: int, country: str = "",
) -> TitlePage:
    path, connection = f"/{country}/title/{title}" if country else f"/title/{title}", None
    try:
        for _ in range(5):
            if connection is None:
                connection = await tunnel.open(HOST)
            response = await connection.get(path, BROWSER, _enough)
            if response.status not in (301, 302, 303, 307, 308):
                return read_page(response.status, path, response.body)
            target = urlsplit(urljoin(f"https://{HOST}{path}", response.headers.get("location", "")))
            if target.hostname != HOST:
                return TitlePage(None)
            path = target.path
            if not connection.reusable:
                connection.close()
                connection = None
        return TitlePage(None)
    finally:
        if connection:
            connection.close()


async def _visitor_country(tunnel: Tunnel) -> str:
    """Where Netflix sends a visitor who does not say which country they want."""
    connection = await tunnel.open(HOST)
    try:
        path = f"/title/{LICENSED_TITLES[0]}"
        response = await connection.get(path, BROWSER, lambda body: len(body) > 500)
        target = urlsplit(urljoin(f"https://{HOST}{path}", response.headers.get("location", "")))
        return read_page(response.status, target.path, response.body).region
    finally:
        connection.close()


async def check_through(tunnel: Tunnel, expected_country: str = "") -> NetflixResult:
    """Check the internet address of a server we are logged in to."""
    async def look(title: int, country: str = "") -> TitlePage:
        page = TitlePage(None)
        for _ in range(2):
            try:
                page = await _open_title(tunnel, title, country)
                if page.available is not None:
                    break
            except TunnelError:
                pass
        return page

    async def visitor_country() -> str:
        try:
            return await _visitor_country(tunnel)
        except TunnelError:
            return ""

    # Ask two things at once instead of following a redirect: which country
    # Netflix sees, and whether that country's page offers the title. There is
    # no such redirect in the United States.
    country = expected_country.lower() if expected_country.isalpha() else ""
    if country == "us":
        country = ""
    region = ""
    if country:
        region, first = await asyncio.gather(
            visitor_country(), look(LICENSED_TITLES[0], country))
    if not country or region.lower() != country:
        country = ""
        first = await look(LICENSED_TITLES[0])
        region = first.region
    if first.available:
        return NetflixResult(FULL, region, first.clip)
    others = await asyncio.gather(
        *(look(title, country) for title in (*LICENSED_TITLES[1:], ORIGINAL_TITLE)))
    region = region or next((page.region for page in others if page.region), "")
    result = _conclude(
        [first.available, *(page.available for page in others[:-1])], others[-1].available, region)
    return NetflixResult(result.status, region, next((p.clip for p in others if p.clip), ""))


# -- as a member ------------------------------------------------------------------------------

LOGIN = f"https://{HOST}/login"
INSIDE = ("/browse", "/profiles", "/ProfilesGate")  # Pages that only members reach.
COOKIES = ("NetflixId", "SecureNetflixId")  # The whole session.
SETTLE = 5  # Seconds until a yes is asked for again.
_MEMBER = "/nq/website/memberapi/release/"
_PROFILE = re.compile(r'"profileName":"((?:[^"\\]|\\.)*)","guid":"([A-Z0-9]{20,40})"')


class SignedOut(Exception):
    """Netflix does not know this session any more."""


def _as_member(cookies: dict[str, str]) -> dict[str, str]:
    return {**BROWSER, "Accept": "application/json",
            "Cookie": "; ".join(f"{name}={cookies[name]}" for name in COOKIES)}


def _question(title: int) -> str:
    return f"{_MEMBER}metadata?movieid={title}"


def read_member(status: int, body: bytes) -> bool | None:
    """Whether a member may watch the title that was asked about. None: no clear answer."""
    if status == 401:
        raise SignedOut
    try:
        answer = json.loads(body) if status == 200 else None
    except ValueError:
        answer = None
    if not isinstance(answer, dict):
        return None
    if isinstance(answer.get("video"), dict):
        return True
    return False if answer.get("name") == "PathBoundError" else None


def _member_sees(answers: list[bool | None]) -> bool | None:
    """From the answers for LICENSED_TITLES and, if none of those is there, ORIGINAL_TITLE."""
    *licensed, original = answers
    if True in licensed:
        return True
    return False if original and None not in licensed else None


async def member_through(tunnel: Tunnel, cookies: dict[str, str]) -> bool | None:
    """Whether a member sees everything through this server, and not only originals."""
    answers: list[bool | None] = []
    connection = await tunnel.open(HOST)
    try:
        async def ask(title: int) -> bool | None:
            nonlocal connection
            if not connection.reusable:
                connection.close()
                connection = await tunnel.open(HOST)
            response = await connection.get(_question(title), _as_member(cookies))
            return read_member(response.status, bytes(response.body))

        for title in (*LICENSED_TITLES, ORIGINAL_TITLE):
            answers.append(await ask(title))
            if answers[-1] and title != ORIGINAL_TITLE:
                await asyncio.sleep(SETTLE)
                answers[-1] = await ask(title)
                if answers[-1]:
                    return True  # Each question less is one less with the user's account.
        return _member_sees(answers)
    finally:
        connection.close()


def member(cookies: dict[str, str]) -> bool | None:
    """The same over the computer's current internet connection."""
    def ask(title: int) -> bool | None:
        page = web.get(f"https://{HOST}{_question(title)}", _as_member(cookies), follow=False)
        return read_member(page.status, page.body)

    answers: list[bool | None] = []
    try:
        for title in (*LICENSED_TITLES, ORIGINAL_TITLE):
            answers.append(ask(title))
            if answers[-1] and title != ORIGINAL_TITLE:
                time.sleep(SETTLE)
                answers[-1] = ask(title)
                if answers[-1]:
                    return True
    except web.WebError:
        return None
    return _member_sees(answers)


def _plain(text: str) -> str:
    """A name as written in a script, where some characters are given by number."""
    return re.sub(r"\\(?:x([0-9A-Fa-f]{2})|u([0-9A-Fa-f]{4})|(.))",
                  lambda found: chr(int(found[1] or found[2], 16)) if found[1] or found[2]
                  else found[3], text)


def read_profiles(page: str) -> dict[str, str]:
    """The names of an account's profiles, by their number."""
    return {number: _plain(name) for name, number in _PROFILE.findall(page)}


def profiles(cookies: dict[str, str]) -> dict[str, str]:
    for attempt in range(3):  # Large pages of Netflix's sometimes end too early.
        try:
            page = web.get(f"https://{HOST}/browse", {**_as_member(cookies), "Accept": "*/*"},
                           follow=False)
        except web.WebError:
            if attempt == 2:
                raise
            continue
        return read_profiles(page.text) if page.status == 200 else {}
    return {}


def profile_of(cookies: dict[str, str]) -> str:
    """The number of the profile that a session is in."""
    return parse_qs(unquote(cookies.get("NetflixId", ""))).get("pg", [""])[0]


def enter(cookies: dict[str, str], number: str) -> dict[str, str]:
    """The same session, in another profile. The website does this when one is chosen."""
    page = web.get(f"https://{HOST}{_MEMBER}profiles/switch?switchProfileGuid={number}",
                   _as_member(cookies), follow=False)
    changed = {**cookies, **{name: value for name, value in page.cookies.items()
                             if name in COOKIES and value}}
    if page.status != 200 or profile_of(changed) != number:
        raise web.WebError("the profile could not be chosen")
    return changed


def sign_out(cookies: dict[str, str]) -> None:
    web.get(f"https://{HOST}/SignOut", {**_as_member(cookies), "Accept": "*/*"}, follow=False)
