"""The app controlled from a terminal: what is typed at one end, and what the window does."""

import dataclasses
import json
import os
import sys
import threading
from multiprocessing.connection import Client

import pytest
from desk import FakeProcess, app, fake, until, win  # noqa: F401
from PyQt6.QtWidgets import QApplication

from immersionvpn.cli import line, program, terminal, words
from immersionvpn.cli.commands import Commands
from immersionvpn.cli.words import Refused, changed_filters, country_of, table
from immersionvpn.core import i18n
from immersionvpn.core.storage import Settings
from immersionvpn.finding import services
from immersionvpn.finding.filters import Filters
from immersionvpn.hosting import directory, host
from immersionvpn.ui import hosting as ui_hosting
from immersionvpn.vpn import engine, programs, splittunnel


@pytest.fixture
def typed(win, tmp_path, monkeypatch, capsys):
    """Type a command, and get its exit code, its answer and what else it says."""
    win.started = True
    win.commands = Commands(win)
    win.commands.listen()
    win.storage.settings.test_on_start = False
    monkeypatch.setattr(terminal, "data_dir", lambda app: tmp_path)
    monkeypatch.setattr(terminal, "start_app", lambda *_: pytest.fail("It is running already"))
    monkeypatch.setattr(programs, "find", lambda program: "openvpn")

    def run(line, meanwhile=lambda: None):
        ended = []
        thread = threading.Thread(
            target=lambda: ended.append(terminal.main(line.split() if isinstance(line, str) else line)),
            daemon=True,
        )
        capsys.readouterr()
        thread.start()

        def done():
            meanwhile()
            return ended

        until(done)
        said = capsys.readouterr()
        return ended[0], said.out.strip(), said.err.strip()

    yield run
    win.commands.stop()


def answers(typed, line, **more):
    code, out, err = typed(line + " --json", **more)
    assert code == 0, out + err
    return json.loads(out)


def let_in():
    """The server accepts whoever comes."""
    for process in FakeProcess.made:
        if process.started and not getattr(process, "let", False):
            process.let = True
            process.on_state(engine.CONNECTED, "")


# -- nothing is forgotten -----------------------------------------------------


def test_every_command_exists_at_both_ends():
    known = set(next(a for a in terminal.build_parser()._actions if a.dest == "command").choices)
    ours = {name[3:] for name in dir(Commands) if name.startswith("do_")}
    assert known - ours == {"folder"}  # The terminal knows that by itself.
    assert ours <= known and set(line._LOOKS) <= ours


def test_every_setting_can_be_reached():
    elsewhere = {
        "country": "country",
        "services": "services",
        "extra_services": "services",
        "removed_services": "services",
        "sources": "sources",
        "split_mode": "apps",
        "split_apps": "apps",
        "sync_folder": "sync",
        "favourites": "favourites",
        "hidden": "hidden",
        "hidden_columns": "columns",
        "filters": "filter",
        "advanced": "window",
        "last_server": "connect",
        "skipped_program": "install",
        "host_accepted": "host",
    }
    remembered = {
        "notice_accepted",
        "tray_explained",
        "changed",
        "column_widths",
        "side_width",
        "format",
    }  # Not the user's choices.
    names = {each.name for each in dataclasses.fields(Settings)}
    assert names == set(words.SETTINGS) | set(elsewhere) | remembered
    assert all(hasattr(Commands, f"do_{name}") for name in elsewhere.values())


# -- connecting ---------------------------------------------------------------


def test_connecting_and_disconnecting(win, typed):
    code, out, err = typed("connect japan", meanwhile=let_in)
    assert code == 0 and "Connected to Japan (vpn3)" in out and "Netflix: May work" in out
    assert "Testing" in err and win.storage.settings.country == "JP"
    assert win.simple.country_box.currentData() == "JP"  # The window agrees.
    state = answers(typed, "status")
    assert state["state"] == "connected" and state["verified"] and state["seen_address"] == "192.0.2.9"
    assert typed("test JP")[0] == 1 and typed("refresh")[0] == 1  # Not through a VPN.
    assert typed("disconnect")[:2] == (0, "Disconnected.") and not win.process
    assert typed("status")[1].startswith("Not connected.")


def test_connecting_to_one_server_leaves_the_present_one(win, typed):
    typed("connect vpn1", meanwhile=let_in)
    code, out, err = typed("connect VPN2", meanwhile=let_in)
    assert code == 0 and win.connected_server.hostname == "vpn2" and "present connection" in err


def test_a_connection_that_fails_says_why(win, typed):
    def refuse():
        for process in FakeProcess.made:
            if process.started and win.process:
                process.on_state(engine.FAILED, engine.REFUSED)

    code, out, err = typed("connect vpn1", meanwhile=refuse)
    assert code == 1 and engine.REFUSED in err and not out


def test_ctrl_c_gives_up_connecting(win, tmp_path, typed):
    pipe = terminal.reach(tmp_path)
    pipe.send_bytes(json.dumps({"command": "connect", "given": {"where": "vpn1"}}).encode())
    until(lambda: win.process and win.process.started)
    pipe.close()
    until(lambda: not win.process and not win.commands._talks)


@pytest.mark.parametrize(
    "line, why",
    [
        ("connect atlantis", "neither a country nor a listed server"),
        ("connect DE", "No servers in Germany"),
        ("connect --last", "not listed any more"),
        ("connect JP --last", "Choose one"),
        ("check", "Not connected"),
        ("test", "choose a country first"),
        ("server nobody", "No listed server"),
        ("favourites add nobody", "No listed server"),
        ("profiles remove nobody", "no profile"),
        ("sources on moon", "no source"),
        ("settings set kill_switch perhaps", "neither on nor off"),
        ("settings set test_seconds 99", "from 4 to 30"),
        ("settings set dns x", "8.8.8.8"),
        ("settings set moon 1", "no setting"),
        ("settings moon", "no setting"),
        ("settings save", "not understood"),
        ("columns hide name", "always stays"),
        ("filter colour=red", "not a filter"),
        ("open tving2", "no service"),
    ],
)
def test_mistakes_are_explained(win, typed, line, why):
    before = dataclasses.asdict(win.storage.settings)
    code, out, err = typed(line)
    assert code == 1 and why in err and not out
    assert dataclasses.asdict(win.storage.settings) == before
    assert why in json.loads(typed(line + " --json")[1])["error"]


def test_a_missing_openvpn_opens_no_dialog(win, typed, monkeypatch):
    monkeypatch.setattr(programs, "find", lambda program: None)
    assert "install openvpn" in typed("connect JP")[2]


# -- servers ------------------------------------------------------------------


def test_testing_and_listing(win, typed):
    code, out, _ = typed("test JP")
    assert code == 0 and out.startswith("3 of 3 servers work.")
    listed = answers(typed, "servers --sort speed --descending")
    assert [each["server"] for each in listed] == ["vpn3", "vpn1", "vpn4", "vpn2"]
    assert listed[0]["services"]["netflix"] == "unsure" and listed[-1]["status"] == "untested"
    assert [e["server"] for e in answers(typed, "servers --country korea")] == ["vpn2"]
    assert len(answers(typed, "servers -n 2")) == 2
    assert "60.0 Mbps" in typed("server vpn3")[1]
    win.confirmed.learn("netflix", "192.0.2.7", False)
    assert typed("forget")[0] == 0 and not win.storage.results and not win.confirmed.own


def test_files_are_not_replaced_unasked(win, typed, tmp_path):
    path = tmp_path / "list.csv"
    assert typed(["servers", "--csv", str(path)])[0] == 0 and "vpn1" in path.read_text("utf-8-sig")
    assert "--force" in typed(["servers", "--csv", str(path)])[2]
    assert typed(["servers", "--csv", str(path), "--force"])[0] == 0
    path = tmp_path / "one.ovpn"
    assert typed(["server", "vpn1", "--save", str(path)])[0] == 0 and "remote" in path.read_text()


def test_favourites_and_hidden_servers(win, typed):
    typed("favourites add vpn1 vpn2")
    assert [s.partition("|")[0] for s in win.storage.settings.favourites] == ["vpn1", "vpn2"]
    win._set_servers(win.servers[1:])  # It is not listed any more, and can still be removed.
    assert "not listed" in typed("favourites")[1]
    typed("favourites remove vpn1")
    assert len(win.storage.settings.favourites) == 1
    typed("hidden add vpn3")
    assert "vpn3" not in typed("servers")[1]
    typed("hidden clear")
    assert "vpn3" in typed("servers")[1]


def test_filters_and_columns_change_the_window(win, typed):
    typed("filter countries=JP,korea max_users=50 search=vpn")
    page = win.advanced
    assert page.filters.countries == ["JP", "KR"] and page.numbers["max_users"].value() == 50
    assert page.search_box.text() == "vpn"
    typed("filter --reset")
    assert page.filters == Filters() and not page.search_box.text()
    typed("columns hide users")
    assert "users" in win.storage.settings.hidden_columns
    typed("columns show users")
    assert "users" not in win.storage.settings.hidden_columns


# -- choices ------------------------------------------------------------------


def test_settings_are_shown_changed_and_reset(win, typed):
    assert typed("settings kill_switch")[:2] == (0, "off")
    typed("settings set kill_switch on")
    typed("settings set dns 94.140.14.14 94.140.15.15")
    typed("settings set theme dark")
    settings = win.storage.settings
    assert settings.kill_switch and settings.dns == "94.140.14.14, 94.140.15.15"
    assert typed("settings on_close")[1] == "tray" and typed("settings set on_close never")[0]
    typed("settings set on_close quit")
    assert settings.on_close == "quit"
    typed("settings reset dns")
    assert not settings.dns and settings.kill_switch and settings.theme == "dark"
    typed("services add unext")
    typed("settings reset --all")
    assert not settings.kill_switch and not settings.theme and not settings.extra_services


def test_every_setting_takes_its_own_value(win):
    for name in words.SETTINGS:
        value = getattr(win.storage.settings, name)
        assert words.setting_value(name, words.spell(value)) == value


def test_services_are_offered_and_ticked(win, typed):
    typed("services tick unext")
    settings = win.storage.settings
    assert settings.extra_services == ["unext"] and "unext" in settings.services
    assert win.simple.service_boxes["unext"].isChecked()
    typed("services untick netflix")
    assert "netflix" not in settings.services and "netflix" in win.simple.service_boxes
    typed("services remove netflix")
    assert settings.removed_services == ["netflix"]
    typed("services add japan")
    assert {s.key for s in services.LOCAL if s.countries == {"JP"}} <= set(settings.extra_services)
    typed("sources off vpnbook community")
    assert settings.sources == ["riseup"]
    typed("sources off mirrors riseup")
    assert not settings.sources and not settings.use_mirrors


def test_settings_travel_in_a_file(win, typed, tmp_path):
    path = tmp_path / "settings-file.json"
    typed("settings set test_seconds 12")
    assert typed(["settings", "save", str(path)])[0] == 0
    typed("settings reset --all")
    assert typed(["settings", "load", str(path)])[0] == 0
    assert win.storage.settings.test_seconds == 12
    (tmp_path / "bad.json").write_text("{}")
    assert "not a settings file" in typed(["settings", "load", str(tmp_path / "bad.json")])[2]


def test_a_shared_folder_asks_whose_settings_count(win, typed, tmp_path, monkeypatch):
    monkeypatch.setattr(program.backup, "cloud_folders", lambda: [])
    folder = tmp_path / "cloud"
    folder.mkdir()
    (folder / program.backup.NAME).write_text(program.backup.pack(win.storage))
    assert "--theirs" in typed(["sync", str(folder)])[2] and not win.storage.settings.sync_folder
    assert typed(["sync", str(folder), "--mine"])[0] == 0
    assert win.storage.settings.sync_folder == str(folder)
    typed("sync off")
    assert not win.storage.settings.sync_folder


def test_questions_need_an_answer(win, typed, monkeypatch):
    assert typed("settings set use_tor on")[0] == 1 and not win.storage.settings.use_tor
    monkeypatch.setattr(terminal, "_ask", lambda *_, **__: "y")
    assert typed("settings set use_tor on")[0] == 0 and win.storage.settings.use_tor
    typed("settings set use_tor off")
    monkeypatch.undo()


def test_yes_answers_questions(win, typed):
    assert typed("settings set use_tor on --yes")[0] == 0 and win.storage.settings.use_tor


@pytest.mark.skipif(sys.platform != "win32", reason="Choosing apps is for Windows only")
def test_choosing_apps(win, typed, monkeypatch):
    monkeypatch.setattr(splittunnel, "supported", lambda: True)
    monkeypatch.setattr(splittunnel, "installed", lambda: True)
    settings, python = win.storage.settings, os.path.abspath(sys.executable)
    assert "program files" in typed("apps only")[2]
    assert typed(["apps", "only", python])[0] == 0
    assert (settings.split_mode, settings.split_apps) == ("only", [python])
    typed(["apps", "remove", python.upper()])
    assert (settings.split_mode, settings.split_apps) == ("", [])


# -- the app itself -----------------------------------------------------------


def test_the_log_and_the_window(win, typed):
    win.log_lines.extend(["one", "two\x1b[31m"])
    assert typed("log -n 1")[1] == "two[31m"  # Nothing in it controls the terminal.
    typed("window advanced")
    assert win.storage.settings.advanced
    typed("window hide")
    assert not win.isVisible()
    typed("window show")
    assert win.isVisible()


def test_hosting_from_the_terminal(win, typed, monkeypatch):
    class FakeHost:
        def __init__(self, plan, changed):
            self.plan, self.changed, self.status = plan, changed, host.Status(host.STARTING, port=plan.port)

        def start(self):
            self.status.state, self.status.address = host.LISTED, "198.51.100.7"
            self.changed()

        def count(self):
            return self.status

        def stop(self, wait=0):
            self.status.state = host.OFF
            self.changed()
            return True

    monkeypatch.setattr(ui_hosting, "Host", FakeHost)
    monkeypatch.setattr(directory, "LIST_URL", "")
    monkeypatch.delenv("YABAI_LIST", raising=False)
    assert "does not exist yet" in typed("host start --yes")[2]
    monkeypatch.setenv("YABAI_LIST", "http://127.0.0.1:1")
    code, _, err = typed("host start")  # Nobody is there to agree.
    assert code and "police see your address" in err and not win.host
    code, out, err = typed("host start --yes")
    assert code == 0 and "198.51.100.7" in out and "police" in err
    assert win.storage.settings.host_accepted and "already" in typed("host start")[2]
    assert answers(typed, "host")["state"] == "listed"
    assert answers(typed, "window host")["view"] == "host"
    assert answers(typed, "host stop")["state"] == "off" and not win.host


def test_an_open_dialog_keeps_its_say(win, typed, monkeypatch):
    monkeypatch.setattr(QApplication, "activeModalWidget", lambda: win)
    assert "dialog is open" in typed("settings set kill_switch on")[2]
    assert not win.storage.settings.kill_switch and typed("status")[0] == 0


def test_an_error_without_a_screen_opens_nothing(win, monkeypatch):
    win.hide()
    monkeypatch.setattr("immersionvpn.ui.window.QMessageBox", None)  # Using it would fail.
    win.report("details")


def test_commands_wait_for_the_first_notice(win, typed, monkeypatch):
    win.started = False
    monkeypatch.setattr(QApplication, "activeModalWidget", lambda: win)
    assert "notice" in typed("connect JP")[2] and not win.process


# -- the line between them ----------------------------------------------------


def test_only_those_with_the_key_are_heard(win, tmp_path, typed):
    place = json.loads((tmp_path / terminal.PLACE).read_text())
    outcome = []

    def knock():
        try:
            Client(place["address"], authkey=b"guess")
        except Exception as error:
            outcome.append(type(error).__name__)

    threading.Thread(target=knock, daemon=True).start()
    until(lambda: outcome)
    assert outcome == ["AuthenticationError"] and not win.commands._talks
    assert typed("status")[0] == 0  # It still listens to the user.
    if sys.platform != "win32":
        assert (tmp_path / terminal.PLACE).stat().st_mode & 0o077 == 0


def test_nobody_is_let_in_while_it_closes(win, tmp_path, typed):
    win.stop_listening()
    assert terminal.reach(tmp_path) is None and not (tmp_path / terminal.PLACE).exists()


@pytest.fixture
def closed(tmp_path, monkeypatch):
    monkeypatch.setattr(terminal, "data_dir", lambda app: tmp_path)
    started = []
    monkeypatch.setattr(terminal, "start_app", lambda *_: started.append(True))
    monkeypatch.setattr(terminal, "START_SECONDS", 0.2)
    return started


def test_looking_does_not_start_the_app(closed, capsys):
    for command in ("status", "quit", "disconnect", "folder"):
        assert terminal.main([command]) == 0
    assert not closed and "not running" in capsys.readouterr().out


def test_the_app_is_started_only_once_the_notice_is_agreed_to(closed, tmp_path, capsys):
    (tmp_path / terminal.PLACE).write_text('{"address": "nowhere", "key": "00"}')  # After a crash.
    assert terminal.main(["connect", "JP"]) == 1 and not closed
    assert "volunteers" in capsys.readouterr().err
    assert terminal.main(["connect", "JP", "--yes"]) == 1 and closed  # Nothing really starts here.
    assert json.loads((tmp_path / "settings.json").read_text())["notice_accepted"]


def test_the_small_program_finds_the_app_beside_it(tmp_path, monkeypatch):
    monkeypatch.setattr(terminal.system, "FROZEN", True)
    monkeypatch.setattr(terminal.sys, "executable", str(tmp_path / "yabaivpn.exe"))
    with pytest.raises(terminal.Problem):
        terminal.find_app()
    portable = tmp_path / "YABAI-NET-VPN-0.11.0-windows-portable.exe"
    portable.touch()
    (tmp_path / "YABAI-NET-VPN-0.11.0-windows-portable.old.exe").touch()
    assert terminal.find_app()[2] == portable
    assert terminal.data_dir(portable) == tmp_path / "YABAI-NET-VPN-Data"
    (tmp_path / "ImmersionVPN.exe").touch()
    assert terminal.find_app()[2].name == "ImmersionVPN.exe"


# -- understanding ------------------------------------------------------------


def test_countries_are_understood(monkeypatch):
    monkeypatch.setattr(i18n, "_language", "de")
    for text, code in {
        "jp": "JP",
        "Japan": "JP",
        "uk": "GB",
        "united states": "US",
        "korea": "KR",
        "Vereinigtes Königreich": "GB",
        "atlantis": "",
        "": "",
        "united": "",
    }.items():
        assert country_of(text) == code, text


def test_filters_are_understood():
    new, search = changed_filters(
        Filters(min_speed=5), "old", ["min_speed=", "services=netflix", "favourites=on", "protocol=TCP"]
    )
    assert (new.min_speed, new.services, new.favourites, new.protocol, search) == (
        0,
        ["netflix"],
        True,
        "tcp",
        "old",
    )
    for wrong in ("min_record=101", "protocol=ftp", "statuses=tired", "countries=JP,moon", "x"):
        with pytest.raises(Refused):
            changed_filters(Filters(), "", [wrong])


def test_tables_line_up_and_hold_nothing_dangerous():
    lines = table(("A", "B"), [("日本", "x"), ("a\nb", "y")]).split("\n")
    assert lines == ["A     B", "日本  x", "a b   y"]
    assert terminal.printable("a\x1b]0;x\x07\u202eb\n") == "a]0;xb\n"
