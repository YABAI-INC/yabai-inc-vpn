"""Watching, favourites, the icon beside the clock, chosen apps, and settings on two computers."""

import dataclasses
import json
import os
import sys
import threading
import time

import pytest
from conftest import row
from desk import FakeProcess, app, choose, connect, fake, firewall, offered, run_test, seen_in, until, win  # noqa: F401
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox

from immersionvpn.core import backup, problems, storage, system, updates, web
from immersionvpn.core.storage import OK, Profile, Storage, TestResult
from immersionvpn.finding import filters, services, sources, tester
from immersionvpn.finding.servers import parse_feed
from immersionvpn.ui import tray
from immersionvpn.ui.connecting import size
from immersionvpn.ui.dialogs import AboutDialog
from immersionvpn.ui.settings import SettingsDialog
from immersionvpn.vpn import engine, helper, programs, splittunnel

APP = r"C:\Program Files\Browser\browser.exe"


def press(monkeypatch, *texts):
    """Answer message boxes by pressing the button with this text. Returns what they said."""
    said, answers = [], list(texts)

    def answer(box):
        said.append(box.text())
        wanted = answers.pop(0) if len(answers) > 1 else answers[0]
        next(b for b in box.buttons() if b.text() == wanted).click()

    monkeypatch.setattr(QMessageBox, "exec", answer)
    return said


# -- starting from what to watch ----------------------------------------------


def test_services_can_be_opened_once_they_work(win, monkeypatch):
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    monkeypatch.setattr(
        services,
        "ask_all",
        lambda wanted: {"netflix": ("full", "JP"), "disney": ("blocked", "JP"), "prime": ("country", "JP")},
    )
    connect(win).on_state(engine.CONNECTED, "")
    until(lambda: win.services)
    shown = [b for b in win.simple.open_buttons if b.isVisible()]
    assert [b.text() for b in shown] == ["Open Netflix", "Open Prime Video"]
    shown[1].click()
    assert opened == ["https://www.primevideo.com"]
    assert set(services.SITES) == set(services.ALL)


# -- servers from before ------------------------------------------------------


def test_the_last_server_and_favourites_are_one_click_away(win, servers, tmp_path):
    assert not win.simple.known.isVisible()
    process = connect(win)
    process.on_state(engine.CONNECTED, "")
    until(lambda: win.verified)
    win.simple.star.click()
    assert win.simple.star.text() == "★"
    win.disconnect_vpn()
    until(lambda: win.process is None)
    settings = Storage(tmp_path).settings
    assert settings.last_server == settings.favourites[0] == servers[2].key
    win.simple.cards[1].star.click()
    (first, second) = [b for b in win.simple.known_buttons if b.isVisible()]
    assert first.text() == "★ Japan · vpn3" and second.text() == "★ Japan · vpn1"
    second.click()
    assert win.connected_server.hostname == "vpn1"


def test_favourites_are_remembered_for_longer_than_others(tmp_path, monkeypatch):
    from conftest import feed

    from immersionvpn.finding.servers import split_feed

    header, rows = split_feed(feed(row("a", "198.51.100.1"), row("b", "198.51.100.2")))
    kept = Storage(tmp_path)
    kept.settings.favourites = ["a|198.51.100.1"]
    kept.merge_listed(header, rows)
    real = time.time()
    monkeypatch.setattr(storage.time, "time", lambda: real + 30 * 86400)
    assert {s.hostname for s in parse_feed(kept.merge_listed(header, {}))} == {"a"}


def test_a_lost_connection_comes_back_by_itself(win):
    connect(win).on_state(engine.CONNECTED, "")
    until(lambda: win.verified)
    FakeProcess.made[0].on_state(engine.FAILED, engine.LOST)
    until(lambda: len(FakeProcess.made) == 2)
    assert win.connected_server.hostname == "vpn1"
    assert win._fallbacks[-1].hostname == "vpn3"  # The lost one, if no other works.


@pytest.mark.parametrize("gate_answers", [True, False])
def test_connecting_at_the_start_waits_for_the_main_list(win, servers, monkeypatch, gate_answers):
    """The small sources answer first, and have nothing in the chosen country."""
    settings, gate = win.storage.settings, threading.Event()
    settings.connect_at_start, settings.country = True, "JP" if gate_answers else ""
    paris = dataclasses.replace(
        servers[0], hostname="paris", ip="198.51.100.77", country="France", country_code="FR", source="riseup"
    )

    def collect(storage, report):
        report(("riseup", [paris]))
        gate.wait(5)
        if gate_answers:
            report(("vpngate", servers))

    win.lists.clear()
    win.servers = []
    monkeypatch.setattr(sources, "collect", collect)
    monkeypatch.setattr(win, "_check_at_start", lambda: None)
    monkeypatch.setattr(
        tester,
        "run",
        lambda some, options, report, cancel: [
            report(
                s,
                TestResult(
                    time=time.time(),
                    status=OK,
                    ping=9,
                    speed=9,
                    country=s.country_code,
                    services=seen_in(s.country_code),
                ),
            )
            for s in some
        ],
    )
    win.start()
    until(lambda: [s.hostname for s in win.servers] == ["paris"])
    QTest.qWait(50)
    assert win._at_start and not win.process and not win.problem
    gate.set()
    until(lambda: win.process)
    assert (win.connected_server.hostname == "paris") != gate_answers


@pytest.mark.parametrize("terminal", [False, True])
def test_the_app_opens_without_a_country(win, servers, fake, monkeypatch, terminal):
    """The country of the last time would be tested at once, without anybody having asked."""
    settings = win.storage.settings
    settings.country = "JP"
    win.fill()
    monkeypatch.setattr(sources, "collect", lambda storage, report: report((sources.GATE, servers)))
    monkeypatch.setattr(win, "_check_at_start", lambda: None)
    win.start(connect=not terminal)  # The terminal may have chosen the country just before.
    until(lambda: not win.loading and win.cancel is None)
    assert (settings.country, win.simple.country_box.currentData()) == (
        ("JP", "JP") if terminal else ("", "")
    )
    assert bool(fake.calls) == terminal
    assert not win.process


def test_coming_back_from_beside_the_clock_is_opening_the_app(win, fake):
    run_test(win)
    win.bring_up()  # It was not hidden.
    assert win.storage.settings.country == "JP"
    win.hide()
    win.bring_up()
    assert win.storage.settings.country == "" == win.simple.country_box.currentData()
    assert not offered(win) and len(fake.calls) == 1


def test_coming_back_disturbs_neither_a_test_nor_a_connection(win, fake):
    fake.gate.clear()
    choose(win, "JP")
    win.hide()
    win.bring_up()
    assert win.cancel and win.storage.settings.country == "JP"
    fake.gate.set()
    until(lambda: win.cancel is None)
    connect(win)
    win.hide()
    win.bring_up()
    assert win.process and win.storage.settings.country == "JP"


def test_a_copy_that_stays_open_hears_of_new_versions(win, monkeypatch):
    """Closing only hides the window, so the app may run for days without starting again."""
    asked, answer = [], [None]
    monkeypatch.setattr(updates, "check", lambda: asked.append(1) or answer[0])
    monkeypatch.setattr(sources, "collect", lambda storage, report: None)
    win.start()
    until(lambda: asked and not win.loading)
    answer[0] = updates.Release("9.9.9", "https://example.com", "", [])
    win.hide()
    win.bring_up()
    QTest.qWait(50)
    assert len(asked) == 1  # Not each time the window is opened.
    win._looked_at -= 3601
    win.hide()
    win.bring_up()
    until(lambda: win.update_button.isVisible())
    answer[0] = None  # No answer does not mean that there is no new version any more.
    win._looked_at -= 3601
    win._look_timer.timeout.emit()  # The window may also stay open.
    until(lambda: len(asked) == 3)
    QTest.qWait(50)
    assert win.update_button.isVisible()
    win.storage.settings.check_updates = False
    win._looked_at -= 3601
    win.bring_up()
    QTest.qWait(50)
    assert len(asked) == 3


def test_looking_for_a_new_version_by_hand(win, monkeypatch):
    """Also if the user does not want to be told of them without asking."""
    win.storage.settings.check_updates = False
    answer = []

    def look():
        if not answer:
            raise updates.UpdateError(updates.NOT_CHECKED)
        return answer[0]

    monkeypatch.setattr(updates, "look", look)
    dialog = AboutDialog(None, win.found_release, win)
    dialog.show()
    assert not dialog.update_now.isVisible() and not dialog.state.isVisible()
    assert any(text.textFormat() == Qt.TextFormat.RichText for text in dialog.findChildren(QLabel))
    for result, text in ((None, "failed"), ([None], "newest"), ([updates.Release("9.9.9", "")], "9.9.9")):
        answer[:] = result or []
        dialog.look.click()
        assert not dialog.look.isEnabled()
        until(dialog.look.isEnabled)
        assert text in dialog.state.text()
        assert dialog.update_now.isVisible() == (text == "9.9.9")
    assert win.update_button.isVisible()
    dialog.update_now.click()
    assert dialog.result() == AboutDialog.DialogCode.Accepted


def test_connecting_when_the_app_starts(win, servers, monkeypatch):
    settings = win.storage.settings
    settings.connect_at_start, settings.last_server = True, servers[1].key
    monkeypatch.setattr(win.storage, "load_listed", lambda: "")
    monkeypatch.setattr(win, "load_servers", lambda: None)
    monkeypatch.setattr(win, "_check_at_start", lambda: None)
    win.start()
    until(lambda: win.process)
    assert win.connected_server is servers[1]


def test_connecting_at_the_very_first_start_waits_for_a_list(win, servers, monkeypatch):
    settings = win.storage.settings
    settings.connect_at_start, settings.last_server = True, servers[1].key
    monkeypatch.setattr(win.storage, "load_listed", lambda: "")
    monkeypatch.setattr(win, "load_servers", lambda: None)
    monkeypatch.setattr(win, "_check_at_start", lambda: None)
    win.lists, win.servers = {}, []
    win.start()
    until(lambda: not win.loading)
    assert not win.process
    win._listed((sources.GATE, servers))
    until(lambda: win.process)
    win.disconnect_vpn()
    until(lambda: not win.process)
    win._listed((sources.RISEUP, []))  # Only once: the user has just ended it.
    assert not win.process


def test_a_country_saved_by_name_becomes_a_code_everywhere(win, servers):
    win.storage.settings.country = "Japan"
    win.advanced.set_country("Japan")
    win._set_servers(servers)
    assert win.storage.settings.country == "JP" and win.advanced.filters.countries == ["JP"]
    assert filters.Filters.load({"countries": ["Japan", "KR"]}).countries == ["KR"]


# -- time and data ------------------------------------------------------------


def test_time_and_data_are_shown(win):
    process = connect(win)
    process.on_state(engine.CONNECTED, "")
    process.on_traffic(5_000_000_000, 12_300_000)  # More than fits in 32 bits.
    until(lambda: win.verified and win.traffic[0])
    win.since -= 3725
    win._show_usage()
    assert win.simple.usage.text().startswith("1:02:0")
    assert "5.0 GB down, 12 MB up" in win.simple.usage.text()
    assert [size(n) for n in (0, 999_999, 1_500_000, 123_456_789)] == ["0 KB", "1000 KB", "1.5 MB", "123 MB"]


# -- the icon beside the clock ------------------------------------------------


@pytest.fixture
def clock(win, monkeypatch):
    """An icon that can be seen, which this test computer may not have."""
    said, quits = [], []
    monkeypatch.setattr(tray.Tray, "usable", property(lambda self: True))
    monkeypatch.setattr(win.tray, "say", lambda title, text: said.append(title))
    monkeypatch.setattr(QApplication, "exit", lambda: quits.append(True))
    win.said, win.quits = said, quits
    return win


def test_closing_while_connected_only_hides_the_window(clock):
    connect(clock).on_state(engine.CONNECTED, "")
    until(lambda: clock.verified)
    clock.close()
    assert not clock.isVisible() and clock.process and clock.said == ["Still connected"]
    clock.tray.opened.emit()
    assert clock.isVisible()
    clock.close()
    assert clock.said == ["Still connected"]  # Explained only once.
    FakeProcess.made[0].on_state(engine.FAILED, engine.LOST)
    until(lambda: "VPN disconnected" in clock.said)  # No window in the way of a film.
    clock.tray.quit_asked.emit()
    until(lambda: clock.quits)


@pytest.mark.parametrize(
    "on_close, connected, stays",
    [
        ("tray", False, True),
        ("tray", True, True),
        ("connected", False, False),
        ("connected", True, True),
        ("quit", False, False),
        ("quit", True, False),
    ],
)
def test_what_closing_the_window_does(clock, on_close, connected, stays):
    clock.storage.settings.on_close = on_close
    if connected:
        connect(clock).on_state(engine.CONNECTED, "")
    clock.close()
    assert not clock.isVisible()
    if not stays:
        until(lambda: clock.quits)
        return
    assert not clock.quits and clock.said == ["Still connected" if connected else "Still running"]
    clock.tray.opened.emit()
    assert clock.isVisible()
    clock.tray.quit_asked.emit()
    until(lambda: clock.quits)


def test_without_an_icon_closing_quits(clock, monkeypatch):
    monkeypatch.setattr(tray.Tray, "usable", property(lambda self: False))  # As on some Linux desktops.
    clock.close()  # Nobody could open the window again.
    assert clock.quits


def test_what_closing_does_is_kept_from_earlier_versions(tmp_path):
    for before, on_close in ((True, "tray"), (False, "quit")):
        (tmp_path / "settings.json").write_text(
            json.dumps({"keep_in_tray": before, "tray_explained": True, "format": 1})
        )
        settings = Storage(tmp_path).settings
        # Whoever did not want the icon gets none, and others hear of the change once.
        assert settings.on_close == on_close and not settings.tray_explained
    Storage(tmp_path).save_settings()
    kept = Storage(tmp_path)
    kept.settings.on_close, kept.settings.tray_explained = "connected", True
    kept.save_settings()
    assert Storage(tmp_path).settings.on_close == "connected" and Storage(tmp_path).settings.tray_explained


def test_windows_shutting_down_is_not_held_up(clock):
    connect(clock)
    QApplication.instance().commitDataRequest.emit(None)
    clock.close()
    until(lambda: clock.quits)


def test_the_icon_says_and_offers_what_fits(win):
    icon = win.tray
    assert icon.connect_action.isVisible() and not icon.disconnect_action.isVisible()
    connect(win).on_state(engine.CONNECTED, "")
    until(lambda: win.verified)
    assert "Connected to Japan" in icon.icon.toolTip() and icon.disconnect_action.isVisible()
    icon.disconnect_action.trigger()
    until(lambda: win.process is None)
    icon.connect_action.trigger()
    assert win.connected_server.hostname == "vpn3"  # Where it was before.


def test_a_second_start_brings_the_window_back(win, monkeypatch):
    from immersionvpn.__main__ import _show_other_copy

    win.listen_for_others()
    win.hide()
    assert _show_other_copy(win.storage)
    until(win.isVisible)
    win.stop_listening()
    assert not _show_other_copy(win.storage)  # One that is closing cannot be asked.


# -- choosing which apps use the VPN ------------------------------------------


@pytest.fixture
def chooser(win, monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Choosing apps is for Windows only")
    monkeypatch.setattr(splittunnel, "supported", lambda: True)
    monkeypatch.setattr(splittunnel, "installed", lambda: False)
    monkeypatch.setattr(helper, "_apps", lambda apps: apps)
    return win


def choose_apps(monkeypatch, mode, *apps):
    def use(dialog):
        dialog.split.setCurrentIndex(dialog.split.findData(mode))
        dialog.split.activated.emit(0)
        for path in apps:
            dialog._add_app(path)
        dialog._save()
        return True

    monkeypatch.setattr(SettingsDialog, "exec", use)


def test_choosing_apps_installs_the_driver_and_tells_the_helper(chooser, monkeypatch):
    win, installed, started = chooser, [], []

    class Split:
        def __init__(self, mode, apps):
            self.about = mode, apps

        def start(self, *addresses):
            started.append((*self.about, *addresses))

        def stop(self):
            started.append("stopped")

    monkeypatch.setattr(splittunnel, "SplitTunnel", Split)
    monkeypatch.setattr(helper.Tasks, "_address", staticmethod(lambda: "192.168.1.5"))
    monkeypatch.setattr(win.rights, "install", installed.append)
    monkeypatch.setattr(FakeProcess, "address", "10.8.0.6")
    monkeypatch.setattr(web, "source", "")
    monkeypatch.setattr(system, "own_program", lambda: r"C:\Immersion VPN\ImmersionVPN.exe")
    said = press(monkeypatch, "Install it")
    choose_apps(monkeypatch, "only", APP, APP.upper())  # The same one twice.
    win.open_settings()
    until(lambda: installed == ["driver"])
    assert "driver" in said[0] and win.storage.settings.split_apps == [APP]
    process = connect(win)
    assert "\nblock-outside-dns" not in process.config  # The other apps still need their DNS.
    process.on_state(engine.CONNECTED, "")
    until(lambda: win.verified)
    ((mode, apps, home, tunnel, server),) = started
    assert (mode, home, tunnel, server) == ("only", "192.168.1.5", "10.8.0.6", "198.51.100.3")
    assert apps == [APP] and web.source == "10.8.0.6"  # Our own checks still use the VPN.
    # A user could even pick this app. OpenVPN is started by it, and would lose its connection.
    win.storage.settings.split_apps.append(system.own_program().upper())
    assert win._chosen_apps() == [APP]
    win.disconnect_vpn()
    until(lambda: win.process is None)
    assert web.source == ""
    assert started[-1] == "stopped"


def test_a_driver_that_cannot_be_installed_leaves_every_app_alike(chooser, monkeypatch):
    said = []

    def fail(name):
        raise splittunnel.SplitError(splittunnel.IN_USE)

    monkeypatch.setattr(chooser.rights, "install", fail)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: said.append(a[2]))
    press(monkeypatch, "Install it")
    choose_apps(monkeypatch, "skip", APP)
    chooser.open_settings()
    until(lambda: said)
    assert "Mullvad" in said[0] and chooser.storage.settings.split_mode == ""
    assert chooser._chosen_apps() == []


def test_apps_are_needed_and_the_driver_can_be_declined(chooser, monkeypatch):
    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: said.append(a[2]))
    press(monkeypatch, "Install it", "Cancel")
    choose_apps(monkeypatch, "skip")
    chooser.open_settings()
    assert "at least one app" in said[0]
    choose_apps(monkeypatch, "skip", APP)
    chooser.open_settings()
    assert chooser.storage.settings.split_mode == ""


def test_a_split_that_fails_is_a_problem_the_user_sees(chooser, monkeypatch):
    settings = chooser.storage.settings
    settings.split_mode, settings.split_apps = "only", [APP]
    monkeypatch.setattr(helper.Tasks, "_address", staticmethod(lambda: ""))
    connect(chooser).on_state(engine.CONNECTED, "")
    until(lambda: chooser.checked)
    assert chooser.simple.where.text() == splittunnel.FAILED
    assert "problem" in chooser.simple.status.text()


def test_the_kill_switch_blocks_only_the_chosen_apps(chooser, firewall, monkeypatch):
    settings = chooser.storage.settings
    settings.split_mode, settings.split_apps = "only", [APP]
    process = connect(chooser)
    firewall.address = "10.211.1.9"
    process.on_state(engine.CONNECTED, "")
    until(lambda: chooser.blocking)
    assert firewall.calls == [("block", ["198.51.100.3"], "10.211.1.9", APP)]


@pytest.mark.parametrize("mode, around", [("", False), ("only", False), ("skip", True)])
def test_the_kill_switch_leaves_room_for_apps_that_go_around_it(chooser, firewall, mode, around):
    settings = chooser.storage.settings
    settings.split_mode, settings.split_apps = mode, [APP]
    process = connect(chooser)
    firewall.address = "10.211.1.9"
    process.on_state(engine.CONNECTED, "")
    until(lambda: chooser.blocking)
    assert firewall.around is around


# -- programs that are out of date --------------------------------------------


def test_an_old_openvpn_can_be_updated_or_left_alone(win, monkeypatch):
    installed = []
    monkeypatch.setattr(win.rights, "install", installed.append)
    monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
    win.show_old_program("2.6.0")
    assert win.program_bar.isVisible() and "2.6.0" in win.program_text.text()
    win.install_program(programs.OPENVPN)
    until(lambda: installed == ["openvpn"] and not win.program_bar.isVisible())
    win.show_old_program("2.6.0")
    win.skip_program()
    assert win.storage.settings.skipped_program == programs.OPENVPN.version
    assert not win.program_bar.isVisible()


@pytest.mark.parametrize(
    "said, old",
    [
        ("OpenVPN 2.6.12 [git:v2.6.12] Windows", "2.6.12"),
        ("OpenVPN 2.7.10 x", ""),
        ("OpenVPN 2.10.0 x", ""),
        ("something else", ""),
    ],
)
def test_which_openvpn_is_out_of_date(monkeypatch, said, old):
    monkeypatch.setattr(programs, "find", lambda program: "openvpn.exe")
    monkeypatch.setattr(
        programs.subprocess, "run", lambda *a, **k: programs.subprocess.CompletedProcess(a, 0, said, "")
    )
    assert programs.outdated() == old


# -- unexpected errors --------------------------------------------------------


def test_unexpected_errors_are_shown_once_and_can_be_reported(win, monkeypatch):
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    said = press(monkeypatch, "Report a problem")
    win.watch_problems()
    win._log_line("TCP connection to 198.51.100.3 failed")

    def broken():
        raise ValueError("no route to 203.0.113.9")

    for _ in range(3):
        thread = threading.Thread(target=broken)
        thread.start()
        thread.join()
    until(lambda: opened)
    QTest.qWait(50)
    assert len(said) == len(opened) == 1
    assert opened[0].startswith(problems.REPORTS) and "ValueError" in opened[0]
    assert "203.0.113.9" not in opened[0] and "198.51.100.3" not in opened[0]


def test_reports_hold_nothing_that_identifies_the_user(monkeypatch):
    monkeypatch.setenv("USERNAME", "Marie Test")
    text = problems.clean(
        "2026-01-02 10:20:30 C:\\Users\\marie\\AppData x\n10.8.0.6 fe80::1c2:3d 2001:db8::7\n"
        "username: marie1\npassword=hunter2\nMarie Test\nme@example.org\nvpn7.opengw.net:443\n"
        "https://site.test/a?token=abc\n-----BEGIN PRIVATE KEY-----\nQUJD\n-----END PRIVATE KEY-----"
    )
    for secret in (
        "marie",
        "Marie",
        "10.8.0.6",
        "fe80",
        "2001:db8",
        "hunter2",
        "example.org",
        "opengw",
        "abc",
        "QUJD",
    ):
        assert secret not in text, secret
    assert "2026-01-02 10:20:30" in text


# -- the same settings elsewhere ----------------------------------------------


@pytest.fixture
def two(tmp_path):
    kept = []
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        kept.append(Storage(tmp_path / name))
    return kept


def test_settings_move_to_another_computer(two, tmp_path, monkeypatch):
    from conftest import feed

    from immersionvpn.finding.servers import split_feed

    one, other = two
    good, strange = row("a", "198.51.100.1"), row("b", "198.51.100.2")
    header, rows = split_feed(feed(good, strange))
    one.settings.favourites = ["a|198.51.100.1"]
    one.settings.theme, one.settings.split_apps = "dark", [APP]
    one.merge_listed(header, rows)
    one.profiles["Tokyo"] = Profile(text="secret profile", password="hush")
    plain = backup.pack(one)
    assert "secret profile" not in plain and "browser.exe" not in plain
    packed = backup.pack(one, "a password")
    assert "secret profile" not in packed and "hush" not in packed and backup.has_profiles(packed)

    with pytest.raises(backup.BackupError):
        backup.unpack(other, packed, "wrong")
    assert other.settings.theme == ""  # Nothing was changed.
    backup.unpack(other, packed, "a password")
    again = Storage(other.folder)
    assert again.settings.theme == "dark" and again.settings.split_apps == []
    assert again.profiles["Tokyo"].password == "hush"
    assert not again.load_listed()  # There is no signed list yet to compare it with.
    again.merge_listed(header, {"b|198.51.100.2": strange})
    backup.unpack(again, plain)
    assert {s.hostname for s in parse_feed(again.load_listed())} == {"a", "b"}


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"kind": "immersion-vpn settings"}'])
def test_other_files_are_refused(two, text):
    with pytest.raises(backup.BackupError):
        backup.unpack(two[0], text)


def test_odd_values_in_a_settings_file_are_left_out(two):
    data = json.loads(backup.pack(two[0]))
    data["settings"].update(
        parallel_tests=100000,
        theme=7,
        kill_switch="yes",
        sync_folder="C:\\x",
        split_mode="only",
        favourites=["a", 5],
    )
    data["changed"] = 9e99
    backup.unpack(two[1], json.dumps(data))
    settings = two[1].settings
    assert (settings.parallel_tests, settings.theme, settings.kill_switch) == (128, "", False)
    assert (settings.sync_folder, settings.split_mode, settings.favourites) == ("", "", ["a"])
    assert settings.changed <= time.time()


def test_two_computers_share_a_folder_and_the_newest_counts(two, tmp_path):
    one, other = two
    folder = tmp_path / "cloud"
    folder.mkdir()
    for kept in two:
        kept.settings.sync_folder = str(folder / "Immersion VPN")
        backup.save_password(kept, "same")
    before = backup.shared(one.settings)
    one.settings.favourites.append("a|1")
    one.profiles["Tokyo"] = Profile(text="x")
    assert backup.note_changes(one, before) and not backup.fetch(one)
    backup.send(one)
    assert backup.fetch(other) and other.settings.favourites == ["a|1"] and "Tokyo" in other.profiles
    assert not backup.fetch(other)  # Nothing new.
    before = backup.shared(other.settings)
    other.settings.favourites.clear()
    time.sleep(0.02)
    assert backup.note_changes(other, before)
    backup.send(other)
    assert backup.fetch(one) and one.settings.favourites == []
    assert os.listdir(folder / "Immersion VPN") == [backup.NAME]


def test_the_window_shares_what_is_changed(win, tmp_path, monkeypatch):
    folder = tmp_path / "cloud"
    folder.mkdir()
    win.storage.settings.sync_folder = str(folder)
    win._sync_timer.setInterval(20)
    win._star(win.servers[0])
    until(lambda: (folder / backup.NAME).exists())
    other = Storage(tmp_path / "other")
    other.folder.mkdir()
    other.settings.sync_folder = str(folder)
    backup.fetch(other)
    before = backup.shared(other.settings)
    other.settings.theme = "dark"
    time.sleep(0.02)
    backup.note_changes(other, before)
    backup.send(other)
    monkeypatch.setattr(win, "load_servers", lambda: None)
    win.start_sync()
    until(lambda: win.storage.settings.theme == "dark")
    win.storage.settings.theme = ""
    win._rebuild()


@pytest.mark.parametrize("former", ["Immersion VPN", "YABAI INC. VPN", "YABAI-INC VPN"])
def test_a_shared_folder_under_a_former_name_is_found(tmp_path, monkeypatch, former):
    monkeypatch.setenv("OneDrive", str(tmp_path))
    assert dict(backup.cloud_folders())["OneDrive"] == str(tmp_path / "YABAI-NET VPN")
    (tmp_path / former).mkdir()
    assert dict(backup.cloud_folders())["OneDrive"] == str(tmp_path / former)


def test_a_folder_with_settings_asks_which_to_use(win, two, tmp_path, monkeypatch):
    folder = str(tmp_path / "cloud")
    os.mkdir(folder)
    two[0].settings.sync_folder, two[0].settings.changed = folder, 5.0
    backup.send(two[0])
    monkeypatch.setattr(backup, "cloud_folders", lambda: [("Cloud", folder)])
    for answer, changed in (("Use those settings", 0), ("Replace with my settings", time.time())):
        said = press(monkeypatch, answer)
        win.storage.settings.sync_folder = ""
        dialog = SettingsDialog(win.storage, win)
        dialog.sync.setCurrentIndex(dialog.sync.findData(folder))
        dialog._save()
        assert "another computer" in said[0]
        assert abs(win.storage.settings.changed - changed) < 5
        assert win.storage.settings.sync_folder == folder


def test_pages_can_be_asked_for_from_the_address_inside_the_vpn(monkeypatch):
    import http.client

    used = []

    def connect(connection):
        used.append(connection.source_address)
        raise OSError("enough")

    monkeypatch.setattr(http.client.HTTPSConnection, "connect", connect)
    for source in ("10.8.0.6", ""):
        monkeypatch.setattr(web, "source", source)
        with pytest.raises(web.WebError):
            web.get("https://example.org")
    assert used == [("10.8.0.6", 0), None]
