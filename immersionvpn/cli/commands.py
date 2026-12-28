"""What the app does when a terminal asks for it. See terminal.py for the other end.

Each command is a method that starts with ``do_``, in one of the files below. One that takes a
while is a generator: it yields nothing while it waits, and Say, Show or Ask to talk to the user.
All of them run where the window does, so they can use everything it has, and must never block
or open a dialog. The answer is a text, and the same as data for ``--json``.
"""

from __future__ import annotations

from .connection import ConnectionCommands
from .line import Line
from .listed import ServerCommands
from .offers import SourceCommands
from .program import AppCommands
from .sharing import HostCommands


class Commands(ConnectionCommands, ServerCommands, SourceCommands, HostCommands, AppCommands, Line):
    """Every command, for the terminals of this user."""
