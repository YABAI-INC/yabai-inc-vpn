"""Further languages, which the user can add from this project's page on GitHub.

They are the files in the folder "languages" of the repository, beside the program and not in
it. index.json names them: {"it": "Italiano"}. A missing text is shown in English.
"""

from __future__ import annotations

import json
import logging
import string

from .. import __version__
from . import i18n, web
from .storage import ADDED, LANGUAGE_CODE, LANGUAGES, OURS, Storage, _write, find_languages

log = logging.getLogger(__name__)

# By the project's number, like the updates: its name may change, and then belong to others.
URL = "https://api.github.com/repositories/1052338252/contents/languages/"
LIMIT = 2_000_000


def _fetch(name: str) -> dict:
    page = web.get(URL + name, {"Accept": "application/vnd.github.raw+json"}, limit=LIMIT)
    if page.status != 200:
        raise web.WebError(f"{name}: status {page.status}")
    found = json.loads(page.body)
    if not isinstance(found, dict):
        raise ValueError(f"{name} is not a list of texts")
    return found


def available() -> dict[str, str]:
    """The languages that can be added, by their codes. Raises OSError or ValueError."""
    return {
        code: name
        for code, name in _fetch("index.json").items()
        if LANGUAGE_CODE.fullmatch(code)
        and code not in OURS
        and isinstance(name, str)
        and 0 < len(name) <= 40
    }


def _blanks(text: str) -> set[tuple]:
    return {part[1:] for part in string.Formatter().parse(text) if part[1] is not None}


def _fits(english: str, other: object) -> bool:
    """Whether a text can stand in for the English one. One with other blanks would fail when
    it is filled in, and one with tags would be shown as a web page."""
    try:
        return (
            isinstance(other, str)
            and bool(other.strip())
            and "<" not in other
            and _blanks(english) == _blanks(other)
        )
    except ValueError:  # A brace that is not closed.
        return False


def add(storage: Storage, code: str, name: str) -> None:
    """Download a language, or its newest texts. Raises OSError or ValueError."""
    found = _fetch(f"{code}.json")
    texts, countries = found.get("texts"), found.get("countries")
    if not isinstance(texts, dict) or not isinstance(countries, dict):
        raise ValueError(f"{code}.json has no texts")
    folder = storage.folder / "languages"
    folder.mkdir(exist_ok=True)
    _write(
        folder / f"{code}.json",
        {
            "name": name,
            "app": __version__,
            "texts": {english: other for english, other in texts.items() if _fits(english, other)},
            "countries": {
                each: called
                for each, called in countries.items()
                if isinstance(called, str) and called and "<" not in called
            },
        },
    )
    find_languages(storage.folder)
    i18n.load.cache_clear()
    if code not in ADDED:
        raise OSError(f"{code}.json could not be saved")


def remove(code: str) -> None:
    """Raises OSError."""
    ADDED[code].unlink(missing_ok=True)
    del ADDED[code], LANGUAGES[code]
    i18n.load.cache_clear()


def renew(storage: Storage) -> bool:
    """After an update of the app, get the texts that are new in it. True if the language in
    use has changed."""
    changed = False
    for code, path in list(ADDED.items()):
        try:
            if json.loads(path.read_text(encoding="utf-8")).get("app") != __version__:
                add(storage, code, LANGUAGES[code])
                changed |= code == i18n.language()
        except (OSError, ValueError) as error:
            log.warning("Language %s stays as it was: %s", code, error)
    return changed
