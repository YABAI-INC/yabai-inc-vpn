"""tools/quality.py must notice what gets worse, and may never make its own limits looser."""

import importlib.util
from pathlib import Path

PATH = Path(__file__).parent.parent / "tools" / "quality.py"
spec = importlib.util.spec_from_file_location("quality", PATH)
quality = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quality)

KNOWN = {"complex": {"a.py f": 15, "a.py solved": 12}, "long": {"a.py": 900}, "silenced": {"noqa": 3}}


def test_what_was_already_there_may_stay_but_not_grow():
    now = {"complex": {"a.py f": 15}, "long": {"a.py": 900}, "silenced": {"noqa": 3}}
    assert not quality.compare(now, KNOWN)
    now = {"complex": {"a.py f": 16}, "long": {"a.py": 901}, "silenced": {"noqa": 4}}
    assert len(quality.compare(now, KNOWN)) == 3


def test_nothing_new_may_join():
    now = {"complex": {"b.py g": 11}, "long": {"b.py": 801}, "silenced": {"skipped tests": 1}}
    assert len(quality.compare(now, KNOWN)) == 3


def test_the_limits_only_get_stricter():
    now = {"complex": {"a.py f": 20, "b.py g": 11}, "long": {"a.py": 850}, "silenced": {"noqa": 9}}
    assert quality.smaller(now, KNOWN) == {
        "complex": {"a.py f": 15}, "long": {"a.py": 850}, "silenced": {"noqa": 3}}  # fmt: skip
