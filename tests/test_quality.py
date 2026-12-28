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


def test_other_copies_of_the_project_are_left_out(tmp_path, monkeypatch):
    """Claude Code keeps its worktrees inside the project."""
    (tmp_path / "pyproject.toml").write_text(
        (PATH.parent.parent / "pyproject.toml").read_text("utf-8"), "utf-8"
    )
    code = "def f(x):\n" + "".join(f"    if x == {n}:\n        return {n}\n" for n in range(12))
    for place in ("tools", ".claude/worktrees/x/tools"):
        (tmp_path / place).mkdir(parents=True)
        (tmp_path / place / "a.py").write_text(code, "utf-8")
    monkeypatch.setattr(quality, "ROOT", tmp_path)
    assert quality.measure()["complex"] == {"tools/a.py f": 13}
