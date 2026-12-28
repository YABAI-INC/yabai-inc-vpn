"""Browser windows of the app's own, apart from the user's usual browser and its data."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from . import system

_NO_WINDOW = 0x08000000 if system.WINDOWS else 0


def find() -> str | None:
    """A browser that can be given a window of its own, with its own rules."""
    if system.MAC:
        places = [
            folder / f"{name}.app/Contents/MacOS/{name}"
            for name in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium")
            for folder in (Path("/Applications"), Path.home() / "Applications")
        ]
        return next((str(place) for place in places if place.is_file()), None)
    if not system.WINDOWS:
        return next(
            filter(
                None,
                map(
                    shutil.which,
                    (
                        "google-chrome",
                        "google-chrome-stable",
                        "microsoft-edge",
                        "microsoft-edge-stable",
                        "brave-browser",
                        "brave",
                        "chromium",
                        "chromium-browser",
                    ),
                ),
            ),
            None,
        )
    import winreg

    # Any program of the user can change the user's own list, so with administrator rights
    # only the computer's list, which only administrators can change, decides what runs.
    roots = (
        (winreg.HKEY_LOCAL_MACHINE,)
        if system.is_admin()
        else (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE)
    )
    for name in ("chrome.exe", "msedge.exe", "brave.exe"):
        for root in roots:
            try:
                path = winreg.QueryValue(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{name}")
            except OSError:
                continue
            if path and Path(path.strip('"')).is_file():
                return path.strip('"')
    return None


def new_profile(folder: Path) -> Path:
    """An empty folder for a browser of its own. Removes those that are no longer used."""
    for old in folder.glob("browser-*"):
        try:
            shutil.rmtree(old.rename(folder / f"old-{time.time_ns()}"), ignore_errors=True)
        except OSError:
            pass  # Its window is still open.
    return Path(tempfile.mkdtemp(prefix="browser-", dir=folder))


def profiles_for(browser: str, folder: Path) -> Path:
    """Where the browser may keep a profile. A snap for Linux may only use a folder of its own."""
    # Ubuntu's "chromium-browser" is only a small script that starts the snap.
    if not (
        "/snap/" in browser
        or os.path.realpath(browser) == "/usr/bin/snap"
        or browser.endswith("/chromium-browser")
        and Path("/snap/bin/chromium").exists()
    ):
        return folder
    name = Path(browser).name.removesuffix("-browser").removesuffix("-stable")
    place = Path.home() / "snap" / name / "common" / "ImmersionVPN"
    place.mkdir(parents=True, exist_ok=True)
    return place


def start(command: list[str], folder: Path, problem: Exception) -> None:
    """Start a browser with the user's normal rights, even if we have administrator rights.

    A browser opens pages from anywhere, so it must never run as administrator. Windows
    Explorer always runs with the user's normal rights, and opens a shortcut as a double
    click would, so it is asked to open one to the browser.
    """
    if not (system.WINDOWS and system.is_admin()):
        subprocess.Popen(command)
        return
    shortcut = folder / "window.lnk"
    made = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "$link = (New-Object -ComObject WScript.Shell).CreateShortcut($env:OWN_LINK); "
            "$link.TargetPath = $env:OWN_TARGET; $link.Arguments = $env:OWN_ARGUMENTS; $link.Save()",
        ],
        env={
            **os.environ,
            "OWN_LINK": str(shortcut),
            "OWN_TARGET": command[0],
            "OWN_ARGUMENTS": subprocess.list2cmdline(command[1:]),
        },
        capture_output=True,
        creationflags=_NO_WINDOW,
        timeout=30,
    )
    if made.returncode or not shortcut.is_file():
        raise problem
    subprocess.Popen([str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "explorer.exe"), str(shortcut)])


def forget(profile: Path) -> None:
    """Remove what a window has kept. It may take a moment to let go of it."""
    for _ in range(20):
        shutil.rmtree(profile, ignore_errors=True)
        if not profile.exists():
            return
        time.sleep(0.25)
