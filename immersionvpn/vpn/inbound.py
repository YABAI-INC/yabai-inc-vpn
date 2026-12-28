"""Let guests of a hosted server through this computer's own firewall. Needs administrator rights.

Only Windows blocks them at first. The rule is for one port of this program, and is there only
while it hosts.
"""

from __future__ import annotations

import logging
import subprocess

from ..core import system
from ..core.i18n import N_
from .killswitch import _netsh

log = logging.getLogger(__name__)

# The app's name in version 1.0.0. It stays, so that a rule which that version left is found.
RULE = "YABAI INC. VPN - guests of the hosted server"
NOT_OPENED = N_("Windows' firewall could not be opened for guests.")


class DoorError(system.Told):
    pass


def open_port(port: int) -> None:
    if not system.WINDOWS:
        return
    close_port()
    program = [f"program={system.own_program()}"] if system.FROZEN else []
    for kind in ("UDP", "TCP"):
        done = _netsh(
            "add",
            "rule",
            f"name={RULE}",
            "dir=in",
            "action=allow",
            "enable=yes",
            "profile=any",
            f"protocol={kind}",
            f"localport={port}",
            *program,
        )
        if done.returncode:
            log.warning("netsh: %s", (done.stdout + done.stderr).strip())
            close_port()
            raise DoorError(NOT_OPENED)


def close_port() -> None:
    if not system.WINDOWS:
        return
    try:
        _netsh("delete", "rule", f"name={RULE}")
    except (OSError, subprocess.SubprocessError):
        log.exception("The firewall's rule for guests could not be removed")
