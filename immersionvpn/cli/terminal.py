"""The command ``yabaivpn``: controls the app from a terminal. See docs/COMMANDS.md.

It only passes on what was typed, and shows the answer. The app does the work, with or without
its window, so that both always agree; see commands.py. If the app is not running, it is
started without its window, because something has to keep the connection when this has ended.

The terminal speaks only English, so that scripts work on every computer.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import subprocess
import sys
import time
import unicodedata
from multiprocessing.connection import Client
from pathlib import Path

if __name__ == "__main__":  # Started as a file, by the small program for Windows.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from immersionvpn import APP_NAME, __version__
from immersionvpn.core import system
from immersionvpn.core.storage import Storage, data_dir

NAME = "yabaivpn"
BACKGROUND = "--background"  # Starts the app without its window; see __main__.py.
PLACE = "terminal.json"  # In the app's folder, while it runs: how to reach it.
START_SECONDS = 45  # A portable copy has to unpack itself first.
OK, FAILED, USAGE, STOPPED = 0, 1, 2, 130

NOTICE = """\
The servers are run by volunteers. They let you see the internet as it looks in another country.
The people running them can see which sites you visit, and many keep logs. Do not use them for
anything private, and follow the law where you live."""


class Problem(Exception):
    """Told to the user, and ends the command."""


# -- what can be typed --------------------------------------------------------


def _path(text: str) -> str:
    return os.path.abspath(os.path.expanduser(text))  # The app has a folder of its own.


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="answer in JSON, for scripts")
    common.add_argument("-y", "--yes", action="store_true", help="say yes to every question")
    common.add_argument(
        "--password-stdin", action="store_true", help="read a password that is needed from the standard input"
    )
    parser = argparse.ArgumentParser(
        prog=NAME,
        description=f"Controls {APP_NAME} from the terminal.",
        epilog=f"“{NAME} COMMAND --help” explains one command.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)

    def add(name: str, about: str, *arguments: tuple) -> None:
        part = commands.add_parser(name, help=about, description=about, parents=[common])
        for names, options in arguments:
            part.add_argument(*names.split(), **options)

    def arg(names: str, about: str, **options) -> tuple:
        return names, {"help": about, **options}

    def flag(names: str, about: str) -> tuple:
        return arg(names, about, action="store_true")

    def some(name: str, about: str) -> tuple:
        return arg(name, about, nargs="*")

    def act(*choices: str) -> tuple:
        return arg("action", "without it, the list is shown", nargs="?", choices=choices)

    force = flag("--force", "replace the file if it exists")
    # Connecting
    add(
        "status",
        "Show the connection, and what the app is doing",
        flag("-w --watch", "go on, and show every change"),
    )
    add(
        "connect",
        "Connect to a country or a server; without one, to the best in the chosen country",
        arg("where", "a country (JP, Japan) or a server's name or address", nargs="?"),
        flag("--last", "to the last server, or the best one near it"),
        flag("--filtered", "to the best server that passes the filters"),
        flag("--no-wait", "do not wait until it is connected"),
    )
    add("disconnect", "End the connection")
    add("check", "Ask the streaming services again over the connection")
    add("open", "Open a streaming service in the browser", arg("service", "such as netflix"))
    add("unblock", "Unblock the internet after the kill switch has blocked it")
    # Servers
    add(
        "country",
        "Show or choose the country",
        arg("where", "such as JP or Japan; “none” for no country", nargs="?"),
    )
    add("countries", "List the countries that have servers")
    add(
        "servers",
        "List servers, as the filters of the advanced view allow",
        arg("--country", "only of this country"),
        arg("--search", "only with these words; -word leaves out"),
        flag("--all", "ignore the filters"),
        arg("--sort", "by this column, such as ping, speed or users; see “columns”"),
        flag("--descending", "the other way round"),
        arg("-n --limit", "at most so many; 0 for all (default: 25, and all with --json)", type=int),
        arg("--csv", "write them to this file instead", type=_path, metavar="FILE"),
        force,
    )
    add(
        "server",
        "Show everything about one server",
        arg("name", "its name or address"),
        arg("--save", "save its profile for another program", type=_path, metavar="FILE"),
        force,
    )
    add(
        "test",
        "Test servers; without a name, those of the chosen country",
        some("what", "countries or servers"),
        flag("--filtered", "those that the filters allow, with every service"),
        flag("--stop", "stop the running test"),
    )
    add("refresh", "Download the list of servers again")
    add("favourites", "List or change your favourites", act("add", "remove"), some("names", "servers"))
    add(
        "hidden",
        "List or change the servers that are never shown",
        act("add", "remove", "clear"),
        some("names", "servers"),
    )
    add(
        "filter",
        "Show or change the filters of the advanced view",
        some("changes", "NAME=VALUE, such as min_speed=10 countries=JP,KR; NAME= for any"),
        flag("--reset", "back to the first state"),
    )
    add(
        "columns",
        "List or choose the columns of the advanced view",
        act("show", "hide"),
        some("names", "columns"),
    )
    add("forget", "Clear all test results")
    # Services, sources and profiles
    add(
        "services",
        "List streaming services, or choose them",
        arg(
            "action",
            "tick or untick: what servers should work with; add or remove: what the app offers",
            nargs="?",
            choices=("tick", "untick", "add", "remove"),
        ),
        some("names", "services, or countries for all of theirs"),
    )
    add(
        "sources",
        "List or choose where servers come from",
        act("on", "off"),
        some("names", "such as mirrors, vpnbook or riseup"),
    )
    add(
        "profiles",
        "List, import or remove your own VPN profiles",
        act("import", "remove"),
        some("names", "files to import, or names to remove"),
        arg("--username", "for profiles that need a login; the password is asked for"),
    )
    add("tor", "Show, open or close the browser window that goes through Tor", act("start", "stop"))
    add(
        "host",
        "Share your internet connection as a server for other users of this app",
        arg(
            "action",
            "without it, how it is going; again: ask at once whether others can reach you",
            nargs="?",
            choices=("start", "stop", "again"),
        ),
    )
    # The app
    add(
        "settings",
        "Show or change settings: settings [set NAME VALUE | reset NAME… | save FILE | load FILE]",
        some("words", "see above; or the name of one setting"),
        flag("--all", "with reset: every setting of the app"),
        flag("--without-profiles", "with save and load: leave out your VPN profiles"),
        force,
    )
    add(
        "sync",
        "Show or choose the folder that syncs settings across devices",
        arg("folder", "a folder, the name of a service such as OneDrive, or “off”", nargs="?"),
        flag("--theirs", "use the settings that are in it already"),
        flag("--mine", "replace the settings that are in it already"),
        flag("--with-profiles", "sync your VPN profiles too, protected by a password"),
    )
    add(
        "apps",
        "Show or choose which apps use the VPN (Windows)",
        arg(
            "action",
            "all, skip (all but these) or only (just these); add or remove apps; running: list open ones",
            nargs="?",
            choices=("all", "skip", "only", "add", "remove", "running"),
        ),
        arg("paths", "program files", nargs="*", type=_path),
    )
    add(
        "log",
        "Show the connection log",
        arg("-n --lines", "only the last ones", type=int),
        flag("-f --follow", "go on, and show new lines"),
    )
    add(
        "install",
        "Install or update a program the app needs",
        arg(
            "program",
            "openvpn, wireguard, or the driver for choosing apps",
            choices=("openvpn", "wireguard", "driver"),
        ),
        flag("--not-now", "do not suggest this version of OpenVPN any more"),
    )
    add("uninstall", "Remove the driver for choosing apps", arg("program", "driver", choices=("driver",)))
    add("update", "Look for a new version of the app", flag("--install", "and install it"))
    add("report", "Open a form in the browser to report a problem")
    add("folder", "Show where the app keeps its data")
    add(
        "window",
        "Show or hide the app's window, or choose its view",
        arg("action", "what to do", choices=("show", "hide", "simple", "advanced", "host")),
    )
    add("quit", "Disconnect and close the app")
    return parser


# -- finding the app ----------------------------------------------------------


def _portable_beside(folder: Path) -> Path | None:
    found = [
        path
        for path in folder.glob("*.exe")
        if "portable" in path.name.lower() and not path.name.lower().endswith((".old.exe", ".new.exe"))
    ]
    return max(found, key=lambda path: path.stat().st_mtime, default=None)


def find_app() -> tuple[list[str], str | None, Path | None]:
    """How to start the app, in which folder, and its program file if it is another one."""
    if system.FROZEN and Path(sys.executable).stem.lower() == NAME:  # Windows; see the spec file.
        here = Path(sys.executable).parent
        app = here / "ImmersionVPN.exe"
        if not app.is_file():
            app = _portable_beside(here)
        if not app:
            raise Problem(f"{APP_NAME} was not found. Put this program in the same folder.")
        return [str(app), BACKGROUND], None, app
    program, words, folder = system.command(BACKGROUND)
    return [program, *words], folder, None


def start_app(words: list[str], folder: str | None) -> None:
    # A packed program must unpack itself anew, and not use what is deleted when this ends.
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    if not system.WINDOWS and not system.MAC and not env.get("DISPLAY") and not env.get("WAYLAND_DISPLAY"):
        env.setdefault("QT_QPA_PLATFORM", "offscreen")  # Over SSH, for example: no screen at all.
    nothing, options = subprocess.DEVNULL, {}
    if system.WINDOWS:  # Closing the terminal must not end it.
        options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        options["start_new_session"] = True
    try:
        subprocess.Popen(words, cwd=folder, env=env, stdin=nothing, stdout=nothing, stderr=nothing, **options)
    except OSError as error:
        raise Problem(f"{APP_NAME} could not be started: {error}") from error


def reach(folder: Path):
    """The running app, or None."""
    from multiprocessing import AuthenticationError

    try:
        found = json.loads((folder / PLACE).read_text("utf-8"))
        return Client(found["address"], authkey=bytes.fromhex(found["key"]))
    except (OSError, EOFError, ValueError, KeyError, TypeError, AuthenticationError):
        return None  # Not running, or it ended without tidying up.


def reach_or_start(folder: Path, words: list[str], place: str | None, yes: bool):
    if pipe := reach(folder):
        return pipe
    storage = Storage(folder)
    if not storage.settings.notice_accepted:
        print(NOTICE, file=sys.stderr)
        if not yes and _ask("Do you understand? [y/N] ").lower() not in ("y", "yes"):
            raise Problem("Nothing was done. Agree by answering y, or with --yes.")
        storage.settings.notice_accepted = True
        storage.save_settings()
    start_app(words, place)
    print(f"Starting {APP_NAME} in the background. “{NAME} quit” ends it.", file=sys.stderr)
    until = time.monotonic() + START_SECONDS
    while time.monotonic() < until:
        time.sleep(0.1)
        if pipe := reach(folder):
            return pipe
    raise Problem(f"{APP_NAME} did not start. {folder / 'app.log'} may say why.")


# -- talking to it ------------------------------------------------------------


def printable(text: str) -> str:
    """Volunteers name their servers. None of that may control the terminal."""
    return "".join(
        letter
        for letter in text
        if letter in "\n\t" or unicodedata.category(letter) not in ("Cc", "Cf", "Cs")
    )


def _ask(question: str, secret: bool = False) -> str:
    """The user's answer. Empty if nobody is there to give one."""
    if not sys.stdin or not sys.stdin.isatty():
        return ""
    print(question, end="", file=sys.stderr, flush=True)
    try:
        return getpass.getpass("") if secret else input()
    except EOFError:
        return ""


def _answer(message: dict, options: argparse.Namespace) -> str | bool | None:
    question = printable(message["ask"])
    if message.get("secret"):
        if options.password_stdin:
            return sys.stdin.readline().rstrip("\r\n")
        return _ask(question + ": ", secret=True) or None
    if options.yes:
        return True
    return _ask(question + " [y/N] ").lower() in ("y", "yes")


def _show(message: dict, as_json: bool) -> None:
    if as_json:
        # Some shells, such as Windows' older PowerShell, misread other characters in a pipe.
        print(
            json.dumps(
                message.get("data"),
                ensure_ascii=not sys.stdout.isatty(),
                indent=None if message.get("more") else 2,
            ),
            flush=True,
        )
    elif message.get("text"):
        print(printable(message["text"]), flush=True)


def converse(pipe, options: argparse.Namespace) -> int:
    """Send the command, and show what comes back until it has ended."""
    given = {
        name: value
        for name, value in vars(options).items()
        if name not in ("command", "json", "yes", "password_stdin")
    }
    pipe.send_bytes(json.dumps({"command": options.command, "given": given}).encode())
    while True:
        try:
            while not pipe.poll(0.2):  # Not longer, so that Ctrl+C works everywhere.
                pass
            message = json.loads(pipe.recv_bytes())
        except (EOFError, OSError):
            if options.command == "quit":
                return OK
            raise Problem(f"{APP_NAME} has closed.") from None
        if "ask" in message:
            pipe.send_bytes(json.dumps({"answer": _answer(message, options)}).encode())
        elif "say" in message:
            print(printable(message["say"]), file=sys.stderr, flush=True)
        elif "error" in message:
            raise Problem(message["error"])
        else:
            _show(message, options.json)
            if not message.get("more"):
                return message.get("code", OK)


def _without_app(options: argparse.Namespace, folder: Path) -> int | None:
    """What needs no running app. None if it does."""
    message = {
        "folder": {"text": str(folder), "data": {"folder": str(folder)}},
        "status": {
            "text": f"Not connected. {APP_NAME} is not running.",
            "data": {"state": "disconnected", "running": False},
        },
        "quit": {"text": f"{APP_NAME} is not running.", "data": {"running": False}},
        "disconnect": {
            "text": f"Not connected. {APP_NAME} is not running.",
            "data": {"state": "disconnected", "running": False},
        },
    }.get(options.command)
    if not message:
        return None
    _show(message, options.json)
    return OK


def main(words: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if stream:  # An old terminal may not know every character. Files get UTF-8.
            stream.reconfigure(errors="replace", **({} if stream.isatty() else {"encoding": "utf-8"}))
    words = sys.argv[1:] if words is None else words
    options = build_parser().parse_args(words or ["--help"])
    try:
        start, place, app = find_app()
        folder = data_dir(app)
        pipe = None if options.command == "folder" else reach(folder)
        if not pipe and (code := _without_app(options, folder)) is not None:
            return code
        pipe = pipe or reach_or_start(folder, start, place, options.yes)
        with pipe:
            return converse(pipe, options)
    except Problem as problem:
        if options.json:
            _show({"data": {"error": str(problem)}}, True)
        else:
            print(printable(str(problem)), file=sys.stderr)
        return FAILED
    except KeyboardInterrupt:
        return STOPPED
    except BrokenPipeError:  # Such as "yabaivpn servers | head".
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return OK


if __name__ == "__main__":
    sys.exit(main())
