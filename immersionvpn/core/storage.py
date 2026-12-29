"""Settings, saved test results and recently listed servers."""

from __future__ import annotations

import base64
import binascii
import json
import logging
import os
import re
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .. import FILE_NAME, FORMER_FILE_NAME
from . import system

log = logging.getLogger(__name__)

LANGUAGES = {  # "" follows the computer.
    "": "",
    "en": "English",
    "es": "Español",
    "fr": "Français",
    "de": "Deutsch",
    "pt": "Português (Brasil)",
    "ja": "日本語",
    "ko": "한국어",
    "zh_CN": "简体中文",
    "zh_TW": "繁體中文",
}
OURS = frozenset(LANGUAGES)  # Those that come with the app.
ADDED: dict[str, Path] = {}  # The files of further ones the user has added. See languages.py.
LANGUAGE_CODE = re.compile(r"[a-z]{2,3}(_[A-Z]{2})?")

RESULT_LIFETIME = 24 * 60 * 60
FRESH = 10 * 60  # Recent enough to offer a server without testing it again.
LISTED_LIFETIME = 8 * 60 * 60  # Of older ones, only about 3 in 100 still work.
KEPT_LIFETIME = 60 * 24 * 60 * 60  # Those the user marked, or used last, may come back.
MAX_LISTED = 600

OK, FULL_UP, OFFLINE, BROKEN, REFUSED = "ok", "full", "offline", "broken", "refused"


def _portable_dir(program: Path | None) -> Path | None:
    """The portable version keeps its data beside itself, if it can."""
    if not program and getattr(sys, "frozen", False):
        program = Path(sys.executable)
    if program and "portable" in program.name.lower():
        beside = program.parent
        # Its name up to version 0.10, and up to 1.2.
        former = (beside / "ImmersionVPN-Data", beside / f"{FORMER_FILE_NAME}-Data")
        return next((f for f in former if f.is_dir()), beside / f"{FILE_NAME}-Data")
    return None


def data_dir(program: Path | None = None) -> Path:
    """Where ``program`` keeps its data; without it, this one."""
    if portable := _portable_dir(program):
        try:
            portable.mkdir(exist_ok=True)
            (portable / "app.log").open("a").close()
            return portable
        except OSError:
            pass  # A read-only disk, for example. Use the normal place.
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        path = base / "ImmersionVPN"
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / "ImmersionVPN"
    else:
        path = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "immersionvpn"
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        path.chmod(0o700)  # Keys and passwords of the user's own profiles are in there.
    return path


def _write(path: Path, data: object) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    try:
        temporary.write_text(json.dumps(data), encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        log.exception("Could not save %s", path.name)


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log.warning("Ignoring unreadable %s", path.name)
        return {}


def find_languages(folder: Path) -> None:
    """Offer the languages that were added."""
    for path in (folder / "languages").glob("*.json"):
        data = _read(path)
        if (
            path.stem not in OURS
            and LANGUAGE_CODE.fullmatch(path.stem)
            and isinstance(data.get("name"), str)
            and isinstance(data.get("texts"), dict)
            and isinstance(data.get("countries"), dict)
        ):
            LANGUAGES[path.stem], ADDED[path.stem] = data["name"], path


@dataclass
class Settings:
    notice_accepted: bool = False
    language: str = ""  # One of LANGUAGES.
    theme: str = ""  # "" follows the computer.
    advanced: bool = False
    country: str = ""  # A two-letter code.
    # Where servers come from, besides VPN Gate's list. See sources.py.
    use_mirrors: bool = True
    use_tor: bool = False  # See tor.py.
    sources: list[str] = field(default_factory=lambda: ["vpnbook", "riseup", "community"])
    format: int = 1  # Of these settings. See modern().
    # Testing
    test_on_start: bool = True
    check_updates: bool = True  # Ask GitHub, when starting, whether there is a new version.
    # What a server should work with, as ticked on the main screen.
    services: list[str] = field(default_factory=lambda: ["netflix", "disney", "prime"])
    extra_services: list[str] = field(default_factory=list)  # Also offered there.
    removed_services: list[str] = field(default_factory=list)  # Main ones no longer offered.
    test_local: bool = True  # Services of the server's own country, in the advanced view.
    test_speed: bool = True
    speed_test_count: int = 12
    parallel_tests: int = 64
    test_seconds: int = 8
    full_retries: int = 4
    use_account: bool = True  # Check with the user's own account, if there is one.
    account_checks: int = 5  # Servers to check with the user's own account. See confirmed.py.
    first_profile_only: bool = True  # Stop asking about a server once one profile works.
    account_on_connect: bool = False  # Also ask with it after each time of connecting.
    share_checks: bool = True  # Tell others which of them work.
    # Connecting
    leak_protection: bool = True
    dns: str = ""
    connect_seconds: int = 40
    fallback_attempts: int = 4
    reconnect: bool = True  # To the next best server, after a connection is lost.
    kill_switch: bool = False  # See killswitch.py.
    check_after_connect: bool = True
    last_server: str = ""  # The key of the server that was connected last.
    connect_at_start: bool = False
    # Which apps use the VPN. See splittunnel.py for the modes.
    split_mode: str = ""
    split_apps: list[str] = field(default_factory=list)
    # The window
    on_close: str = "tray"  # What closing the window does. One of ON_CLOSE.
    tray_explained: bool = False
    start_with_system: bool = False
    skipped_program: str = ""  # The version of OpenVPN the user did not want to update to.
    # The same settings on several computers. See backup.py.
    sync_folder: str = ""
    changed: float = 0  # When the user last changed something worth sharing.
    # Hosting a server. See hosting/.
    host_accepted: bool = False  # The user has read what it means, and agreed.
    host_guests: int = 5
    host_speed: int = 20  # Megabits per second, for all guests together.
    host_port: int = 0  # 0 until one is chosen.
    # Advanced view
    favourites: list[str] = field(default_factory=list)
    hidden: list[str] = field(default_factory=list)
    hidden_columns: list[str] = field(default_factory=list)
    filters: dict = field(default_factory=dict)  # See filters.py.
    column_widths: dict = field(default_factory=dict)  # Only those the user has changed.
    side_width: int = 0  # Of the panel on the right. 0 is as wide as it needs.

    ON_CLOSE = ("tray", "connected", "quit")  # The second hides it only while connected.
    RANGES = {  # Not fields: they have no annotation.
        "speed_test_count": (1, 30),
        "parallel_tests": (4, 128),
        "test_seconds": (4, 30),
        "full_retries": (0, 10),
        "account_checks": (1, 15),
        "connect_seconds": (15, 120),
        "fallback_attempts": (1, 10),
        "host_guests": (1, 20),
        "host_speed": (1, 200),
        "host_port": (0, 65535),
    }

    def tidy(self) -> None:
        for name, (low, high) in self.RANGES.items():
            setattr(self, name, min(high, max(low, int(getattr(self, name)))))
        for name in (
            "favourites",
            "hidden",
            "hidden_columns",
            "services",
            "extra_services",
            "removed_services",
            "sources",
            "split_apps",
        ):
            setattr(self, name, [item for item in getattr(self, name) if isinstance(item, str)])
        self.column_widths = {
            key: min(1000, max(34, width))
            for key, width in self.column_widths.items()
            if isinstance(width, int)
        }
        if self.language not in LANGUAGES:
            self.language = ""
        if self.theme not in ("", "light", "dark"):
            self.theme = ""
        if self.split_mode not in ("", "skip", "only"):
            self.split_mode = ""
        if self.on_close not in self.ON_CLOSE:
            self.on_close = "tray"


@dataclass
class Profile:
    """A VPN profile that the user added."""

    text: str = ""  # As it was in the file.
    country: str = ""  # Learned by testing it.
    username: str = ""
    password: str = ""


def younger(moment: float, limit: float) -> bool:
    """Whether this was less than ``limit`` seconds ago. Computers correct their clocks, so a
    moment may lie a little in the future; one far in the future comes from a wrong clock."""
    return -300 <= time.time() - moment < limit


@dataclass
class TestResult:
    __test__ = False  # Not a pytest class.

    time: float = 0
    status: str = ""
    ping: int | None = None  # Milliseconds.
    # By service: its answer, and the country it sees if it said so.
    services: dict[str, list[str]] = field(default_factory=dict)
    speed: float = 0  # Measured, in megabits per second. 0 if not measured.
    address: str = ""  # Where the server's traffic leaves, which websites see.
    country: str = ""
    good: int = 0  # How many of ...
    tried: int = 0  # ... these tests worked, over time.

    @property
    def fresh(self) -> bool:
        return younger(self.time, FRESH)


def _load(cls, data: object):
    """Build a dataclass from saved JSON, ignoring anything of the wrong type."""
    item = cls()
    if isinstance(data, dict):
        for each in fields(cls):
            value, default = data.get(each.name), getattr(item, each.name)
            if (
                type(value) is type(default)
                or (default is None and type(value) is int)
                or (type(default) is float and type(value) is int)
                or (each.name in ("time", "speed", "changed") and type(value) in (int, float))
            ):
                setattr(item, each.name, value)
    return item


def modern(settings: dict) -> dict:
    """Settings saved by an earlier version, as this one means them."""
    if "on_close" not in settings:
        # Up to version 1.2.2 the app only stayed while connected, or never. Whoever learned of the
        # icon then has not been told that it now stays each time.
        settings = {name: value for name, value in settings.items() if name != "tray_explained"}
        if settings.get("keep_in_tray") is False:
            settings["on_close"] = "quit"
    # Before the further sources were on at first, that none was on was not the user's choice.
    if "format" in settings or settings.get("sources"):
        return settings
    return {name: value for name, value in settings.items() if name != "sources"}


class Storage:
    def __init__(self, folder: Path | None = None):
        self.saved: Callable[[], object] = lambda: None  # Called after saving the settings.
        self.folder = folder or data_dir()
        find_languages(self.folder)  # Before the settings, which may name one of them.
        self.settings: Settings = _load(Settings, modern(_read(self.folder / "settings.json")))
        self.settings.tidy()
        self.results: dict[str, TestResult] = {}
        for key, data in _read(self.folder / "results.json").items():
            result = _load(TestResult, data)
            result.services = {
                name: found
                for name, found in result.services.items()
                if isinstance(found, list)
                and len(found) == 2
                and all(isinstance(part, str) for part in found)
            }
            if result.status and younger(result.time, RESULT_LIFETIME):
                self.results[key] = result

        self._unreadable = False
        self.profiles: dict[str, Profile] = self._load_profiles()

    # Profiles hold keys and passwords, so only this Windows user can read them.

    def _load_profiles(self) -> dict[str, Profile]:
        saved = _read(self.folder / "profiles.json").get("data")
        if not isinstance(saved, str):
            return {}
        try:
            data = json.loads(system.unprotect(base64.b64decode(saved)))
            return {name: _load(Profile, item) for name, item in data.items()}
        except (OSError, ValueError, AttributeError, binascii.Error):
            # Probably a portable version on another computer, where they may still be needed.
            log.warning("The saved profiles belong to another user or computer")
            self._unreadable = True
            return {}

    def save_profiles(self) -> None:
        if self._unreadable:  # Keep what we could not read.
            try:
                os.replace(self.folder / "profiles.json", self.folder / "profiles-old.json")
            except OSError:
                log.exception("Could not set the old profiles aside")
            self._unreadable = False
        data = json.dumps({name: asdict(item) for name, item in self.profiles.items()})
        _write(
            self.folder / "profiles.json", {"data": base64.b64encode(system.protect(data.encode())).decode()}
        )

    def _load_secret(self, name: str) -> object:
        saved = _read(self.folder / name).get("data")
        try:
            return json.loads(system.unprotect(base64.b64decode(saved))) if saved else None
        except (OSError, ValueError, TypeError, binascii.Error):
            return None  # Of another user or computer. A new one is made.

    def _save_secret(self, name: str, data: dict) -> None:
        _write(
            self.folder / name, {"data": base64.b64encode(system.protect(json.dumps(data).encode())).decode()}
        )

    # Whoever has this could take the server's place in the public list.

    def load_host(self) -> object:
        return self._load_secret("host.json")

    def save_host(self, data: dict) -> None:
        self._save_secret("host.json", data)

    # Whoever has this could use the user's account with a streaming service.

    def load_accounts(self) -> dict | None:
        found = self._load_secret("accounts.json")
        return found if isinstance(found, dict) else None

    def save_accounts(self, data: dict) -> None:
        if data:
            self._save_secret("accounts.json", data)
        else:
            (self.folder / "accounts.json").unlink(missing_ok=True)

    def load_checks(self) -> list:
        found = _read(self.folder / "checks.json").get("checks")
        return found if isinstance(found, list) else []

    def save_checks(self, checks: list) -> None:
        _write(self.folder / "checks.json", {"checks": checks})

    def load_mirrors(self) -> tuple[list[str], dict[str, float]]:
        """Known mirror sites, and until when to leave which of them alone."""
        saved = _read(self.folder / "mirrors.json")
        sites, rests = saved.get("sites"), saved.get("rests")
        now = time.time()
        return (
            [site for site in sites if isinstance(site, str)] if isinstance(sites, list) else [],
            # A clock that was wrong must not stop this for ever.
            {
                name: until
                for name, until in rests.items()
                if isinstance(until, (int, float)) and 0 < until - now <= 86400
            }
            if isinstance(rests, dict)
            else {},
        )

    def save_mirrors(self, sites: list[str], rests: dict[str, float]) -> None:
        _write(self.folder / "mirrors.json", {"sites": sites, "rests": rests})

    def add_result(self, key: str, result: TestResult) -> None:
        """Store a finished test, adding it to the server's track record."""
        before = self.results.get(key)
        if before and before.time != result.time:
            result.good, result.tried = before.good, before.tried
        elif before:  # The same test reported again, with its speed.
            result.good, result.tried = before.good, before.tried
            self.results[key] = result
            return
        result.tried += 1
        result.good += result.status == OK
        self.results[key] = result

    def save_settings(self) -> None:
        _write(self.folder / "settings.json", asdict(self.settings))
        self.saved()

    def save_results(self) -> None:
        _write(self.folder / "results.json", {key: asdict(result) for key, result in self.results.items()})

    # Each download of the list holds only about 100 of the servers that exist.
    # Remembering recent ones gives more to choose from, and an instant start.

    def merge_listed(self, header: str, rows: dict[str, str], replace: bool = True) -> str:
        """Remember downloaded rows; returns a list that includes recent ones.

        Without ``replace``, what is already known about a server is kept.
        """
        now = time.time()
        saved = _read(self.folder / "servers.json")
        known = saved.get("rows") if saved.get("header") == header else None
        merged = {}
        kept = self.kept()
        for key, item in (known if isinstance(known, dict) else {}).items():
            if (
                isinstance(item, list)
                and len(item) == 2
                and isinstance(item[1], str)
                and isinstance(item[0], (int, float))
                and younger(item[0], KEPT_LIFETIME if key in kept else LISTED_LIFETIME)
            ):
                merged[key] = item
        merged.update(
            {key: [now, row if replace or key not in merged else merged[key][1]] for key, row in rows.items()}
        )
        newest = sorted(merged.items(), key=lambda item: (item[0] not in kept, -item[1][0]))[:MAX_LISTED]
        _write(self.folder / "servers.json", {"header": header, "rows": dict(newest)})
        return "\n".join([header, *(item[1] for _, item in newest)])

    def kept(self) -> set[str]:
        """The keys of servers to remember for longer."""
        return {*self.settings.favourites, self.settings.last_server}

    def kept_rows(self) -> tuple[str, dict[str, str]]:
        """The list's header and rows for the user's favourites, to take them elsewhere."""
        saved, kept = _read(self.folder / "servers.json"), self.kept()
        rows, header = saved.get("rows"), saved.get("header")
        if not isinstance(rows, dict) or not isinstance(header, str):
            return "", {}
        return header, {
            key: item[1]
            for key, item in rows.items()
            if key in kept and isinstance(item, list) and len(item) == 2 and isinstance(item[1], str)
        }

    def load_listed(self) -> str:
        saved = _read(self.folder / "servers.json")
        rows = saved.get("rows")
        if not isinstance(rows, dict) or not isinstance(saved.get("header"), str):
            return ""
        return "\n".join(
            [
                saved["header"],
                *(
                    item[1]
                    for item in rows.values()
                    if isinstance(item, list) and len(item) == 2 and isinstance(item[1], str)
                ),
            ]
        )
