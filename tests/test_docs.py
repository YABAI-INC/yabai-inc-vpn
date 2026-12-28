"""docs/FEATURES.md is the list all versions follow, so it must fit the program."""

import re
from dataclasses import fields
from pathlib import Path

from immersionvpn import APP_NAME, FILE_NAME, FORMER_FILE_NAME, __version__, release_file
from immersionvpn.cli import commands, terminal
from immersionvpn.core import storage

ROOT = Path(__file__).parent.parent
TEXT = (ROOT / "docs" / "FEATURES.md").read_text("utf-8")
FEATURES, CODE = TEXT.split("## Where it is in the code")
MARKS = {"Yes", "Planned", "Later", "System", "No"}


def rows(text):
    """The cells of each table row, without titles and lines."""
    found = [
        [cell.strip() for cell in line.strip("|").split("|")]
        for line in text.splitlines()
        if line.startswith("|")
    ]
    return [row for row in found if row[0] not in ("Feature", "Files", "Mark", "---")]


def test_every_setting_belongs_to_a_feature():
    named = [name for row in rows(FEATURES) if len(row) == 7 for name in re.findall("`(.+?)`", row[1])]
    assert sorted(named) == sorted(field.name for field in fields(storage.Settings))


def test_every_feature_has_a_mark_for_every_system():
    listed = [row for row in rows(FEATURES.split("## The simple screen")[1])]
    assert len(listed) > 30
    for row in listed:
        assert len(row) == 7 and set(row[2:]) <= MARKS, row[0]
        assert row[2] == "Yes", row[0]  # Nothing is listed that Windows does not have.
    names = [row[0] for row in listed]
    assert len(set(names)) == len(names)


def test_every_file_of_the_program_is_explained():
    named = re.findall(r"`(\w+\.py)`", CODE)
    files = {path.name for path in (ROOT / "immersionvpn").rglob("*.py")} - {"__init__.py", "__main__.py"}
    assert sorted(named) == sorted(files)


def test_the_name_is_the_same_everywhere():
    """What cannot read it from the program has to be changed by hand."""
    setup = (ROOT / "packaging" / "installer.iss").read_text("utf-8")
    assert f'#define AppName "{APP_NAME}"' in setup and f'#define FileName "{FILE_NAME}"' in setup
    assert f'#define AppVersion "{__version__}"' in setup
    build = (ROOT / ".github" / "workflows" / "build.yml").read_text("utf-8")
    for kind in ("windows-setup.exe", "windows-portable.exe", "linux-amd64-portable.tar.gz"):
        assert f'"{release_file(kind, "$version")}"' in build
        assert f"`{release_file(kind, '…')}`" in (ROOT / "README.md").read_text("utf-8")


def test_former_versions_find_their_updates():
    """They look for these files by the app's name up to version 1.2."""
    assert FORMER_FILE_NAME == "YABAI-INC-VPN"
    build = (ROOT / ".github" / "workflows" / "build.yml").read_text("utf-8")
    assert "for kind in windows-setup.exe windows-portable.exe; do" in build
    assert f'"dist/{FORMER_FILE_NAME}-$version-$kind"' in build
    assert 'f"{FORMER_FILE_NAME}-Portable"' in (ROOT / "packaging" / "linux.py").read_text("utf-8")


def test_only_the_window_and_the_terminal_know_the_window():
    for part in ("core", "finding", "vpn", "hosting"):
        for path in (ROOT / "immersionvpn" / part).glob("*.py"):
            assert not re.search(r"^ *from \.\.(ui|cli)|QtWidgets", path.read_text("utf-8"), re.M), path


def test_every_command_is_explained():
    text = (ROOT / "docs" / "COMMANDS.md").read_text("utf-8")
    named = {row[0].strip("`").split()[0] for row in rows(text) if row[0].startswith("`")}
    parser = terminal.build_parser()
    known = set(next(action.choices for action in parser._actions if action.dest == "command"))
    assert known == {name for name in named if not name.startswith(("-", "yabaivpn"))}
    assert known == {name[3:] for name in dir(commands.Commands) if name.startswith("do_")} | {"folder"}
    for words in re.findall(r"`((?:{})(?: [^`]+)?)`".format("|".join(known)), text):
        parser.parse_args(
            re.sub(r'"[^"]*"', "text", words).split()
            + ({"server": ["x"], "open": ["x"], "install": ["openvpn"], "window": ["show"]}.get(words, []))
        )  # Ends the test if it is not understood.


def test_links_and_pictures_in_the_documents_exist():
    for page in (ROOT / "README.md", *(ROOT / "docs").glob("*.md")):
        text = page.read_text("utf-8")
        for link in re.findall(r"\]\(([^)#]+)\)", text) + re.findall(r'src="([^"]+)"', text):
            assert link.startswith("https://") or (page.parent / link).exists(), link
