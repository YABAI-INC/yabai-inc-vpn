"""How the window behaves: the two views, the filters and the pages of the settings."""

import dataclasses
import json
from pathlib import Path

import pytest
from PyQt6.QtCore import QPoint, QPointF, QSize, Qt
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QPushButton

from immersionvpn.core import system, web
from immersionvpn.finding import netflix, services
from immersionvpn.finding.filters import Filters
from immersionvpn.ui import columns, globe, theme, widgets, window
from immersionvpn.ui.settings import SettingsDialog
from immersionvpn.ui.widgets import StepBox

from desk import app, choose, fake, offered, run_test, until, win  # noqa: F401


# -- the two views ------------------------------------------------------------


def test_the_line_slides_to_the_chosen_view(win):
    switch = win.view_switch
    assert switch.current == 0 and switch._at == 0
    QTest.mouseClick(switch.buttons[1], Qt.MouseButton.LeftButton)
    assert win.storage.settings.advanced and win.pages.currentIndex() == 1
    until(lambda: 0 < switch._at < 1)  # On its way.
    until(lambda: switch._at == 1)
    assert switch.buttons[1].isChecked() and not switch.buttons[0].isChecked()
    QTest.mouseClick(switch.buttons[1], Qt.MouseButton.LeftButton)  # Already there.
    assert win.storage.settings.advanced and switch.buttons[1].isChecked()


def test_the_simple_view_has_one_size_and_the_advanced_one_any(win):
    small = win.size()
    assert win.minimumSize() == win.maximumSize() == small
    assert not win.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint
    win.set_advanced(True)
    assert win.maximumSize() == window._ANY and win.width() > small.width()
    assert win.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint
    win.resize(win.width() - 30, win.height() - 20)
    wide = win.size()
    win.set_advanced(False)
    assert win.size() == small
    win.set_advanced(True)
    assert win.size() == wide  # As it was left.


def test_nothing_stays_marked_after_a_click(win):
    win.set_advanced(True)
    texts = ("Settings", "More ▾", "Advanced view", "Simple view", "Reset filters", "More filters ▾")
    found = {b.text(): b for b in win.findChildren(QPushButton) if b.text() in texts}
    assert set(found) == set(texts)
    for button in found.values():  # Still reached with the Tab key.
        assert button.focusPolicy() == Qt.FocusPolicy.TabFocus, button.text()


def test_choose_for_me_waits_for_a_country(win):
    assert not win.simple.choose_button.isEnabled()
    choose(win, "JP")
    until(lambda: win.cancel is None)
    assert win.simple.choose_button.isEnabled()
    choose(win, "")
    assert not win.simple.choose_button.isEnabled()


def test_a_chosen_country_without_servers_stays_visible(win, servers):
    """It said "No servers in Australia" while the box showed no country."""
    win.storage.settings.country = "AU"
    win._set_servers(servers)
    box = win.simple.country_box
    assert box.currentData() == "AU" and box.currentText().startswith("Australia")
    assert "No servers in Australia" in win.simple.message.text()
    assert not win.simple.choose_button.isEnabled()


def test_the_link_opens_the_page_with_the_services(win, monkeypatch):
    opened = []
    monkeypatch.setattr(
        SettingsDialog,
        "exec",
        lambda dialog: opened.append(list(dialog._pages)[dialog.tabs.currentIndex()]) or 0,
    )
    next(b for b in win.simple.findChildren(QPushButton) if b.objectName() == "small").click()
    assert opened == ["services"]


def test_the_globe_knows_every_country_there_can_be():
    known = json.loads(Path(system.asset("world.json")).read_text("utf-8"))["places"]
    needed = {code for service in services.ALL.values() for code in service.countries}
    assert needed | {"JP", "KR", "US", "RU", "VN", "TH", "GB"} <= set(known)
    assert all(-90 <= north <= 90 and -180 <= east <= 180 for east, north in known.values())


def test_the_globe_stands_still_when_windows_should_not_move(app, monkeypatch):
    monkeypatch.setattr(globe, "_still", lambda: True)
    shown = globe.Globe(148)
    shown.show()
    shown.show_state("JP", globe.BUSY)
    east, north = globe._world()[1]["JP"]
    assert not shown._timer.isActive()
    assert abs(shown.east - east) < 0.01 and abs(shown.north - north) < 0.01


# -- filters ------------------------------------------------------------------


def presses(box, count, up=True):
    seen = []
    for _ in range(count):
        box.stepBy(1 if up else -1)
        seen.append(box.value())
    return seen


def test_the_arrows_of_a_filter_leave_out_a_few_servers_at_a_time(app):
    users = [*range(100)]
    box = StepBox((1, 2, 5, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 200, 500), True, lambda: users)
    box.setRange(0, 1000)
    assert not box.stepEnabled() & box.StepEnabledFlag.StepUpEnabled  # "Any" is the top.
    assert presses(box, 3, up=False) == [90, 80, 70]
    assert presses(box, 4) == [80, 90, 100, 0]
    speeds = [3, 4, 5, 6, 8, 12, 20, 30, 50]
    box = StepBox((1, 2, 3, 4, 5, 6, 8, 10, 12, 20, 50, 100), False, lambda: speeds)
    box.setRange(0, 1000)
    assert presses(box, 3) == [4, 5, 6]  # 1 to 3 would change nothing.
    assert presses(box, 4, up=False) == [5, 4, 3, 0]


def test_the_arrows_work_without_any_servers(app):
    box = StepBox((10, 20, 30), False, lambda: [])
    box.setRange(0, 100)
    assert presses(box, 4) == [10, 20, 30, 30] and presses(box, 1, up=False) == [0]


def test_the_arrows_follow_the_servers_shown(win):
    run_test(win)
    win.set_advanced(True)
    win.advanced.numbers["min_speed"].stepBy(1)
    assert 0 < len(win.advanced.model.rows) < 3


def test_all_countries_can_be_selected_and_deselected(win):
    win.set_advanced(True)
    menu = win.advanced.country_menu
    action = menu._alls[0][0]
    assert action.text() == "Select all"
    action.trigger()
    assert action.text() == "Deselect all" and set(menu.ticked()) == {"JP", "KR"}
    assert all(a.isChecked() for a in menu.actions_by_key.values())
    menu.actions_by_key["KR"].trigger()
    assert action.text() == "Select all" and menu.ticked() == ["JP"]
    action.trigger()
    action.trigger()
    assert menu.ticked() == []


def test_reset_filters_brings_back_the_first_state(win):
    run_test(win)
    win.set_advanced(True)
    page = win.advanced
    page.search_box.setText("vpn1")
    page.numbers["min_speed"].setValue(5)
    page.unusable_button.click()
    assert page.clear_button.isEnabled()
    page.clear_button.click()
    assert page.filters == Filters() and page.filters.hide_unusable
    assert not page.search_box.text() and not page.clear_button.isEnabled()


def test_shift_and_the_wheel_go_sideways(win):
    win.set_advanced(True)
    QApplication.processEvents()
    table = win.advanced.table
    bar = table.horizontalScrollBar()
    assert bar.maximum() > 0

    def turn(target, amount, keys):
        QApplication.sendEvent(
            target,
            QWheelEvent(
                QPointF(5, 5),
                QPointF(target.mapToGlobal(QPoint(5, 5))),
                QPoint(),
                QPoint(0, amount),
                Qt.MouseButton.NoButton,
                keys,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            ),
        )

    turn(table.viewport(), -120, Qt.KeyboardModifier.NoModifier)
    assert bar.value() == 0
    turn(table.viewport(), -120, Qt.KeyboardModifier.ShiftModifier)
    assert bar.value() > 0
    turn(table.frozen.viewport(), 120, Qt.KeyboardModifier.ShiftModifier)  # Above the names.
    assert bar.value() == 0


def test_the_view_buttons_never_get_an_outline(win, app):  # noqa: F811
    """The focus wanders there when what had it disappears, so it must not show."""
    theme.apply(app, "light")
    win.activateWindow()
    until(win.isActiveWindow)
    win.simple.country_box.setFocus()
    button = win.view_switch.buttons[0]
    before = button.grab().toImage()
    button.setFocus()
    assert button.hasFocus()
    shown = button.grab().toImage()
    app.setStyleSheet("")
    assert shown == before


# -- the settings -------------------------------------------------------------


@pytest.fixture
def dialog(win):
    win.storage.settings.test_speed = False
    win.storage.settings.kill_switch = True
    return SettingsDialog(win.storage, win)


def press(dialog, text):
    next(b for b in dialog.findChildren(QPushButton) if b.text() == text).click()


def test_restore_defaults_changes_only_its_own_page(win, dialog):
    dialog.tabs.setCurrentIndex(list(dialog._pages).index("testing"))
    press(dialog, "Restore defaults")
    assert dialog._boxes["test_speed"].isChecked() and dialog._boxes["kill_switch"].isChecked()
    more = next(b for b in dialog.findChildren(QPushButton) if b.text() == "▾")
    more.menu().actions()[0].trigger()  # All pages.
    assert not dialog._boxes["kill_switch"].isChecked()


def test_every_setting_with_a_box_belongs_to_a_page(dialog):
    names = [name for page in dialog._pages.values() for name in page]
    assert sorted(names) == sorted(dialog._boxes)


def test_all_services_of_a_country_at_once(dialog):
    button, title, keys = next(g for g in dialog._groups if g[1] == "Japan")
    assert button.text() == "Select all"
    button.click()
    assert all(dialog.services[key].isChecked() for key in keys) and button.text() == "Deselect all"
    assert not dialog.services["zdf"].isChecked()
    dialog.services[keys[0]].setChecked(False)
    assert button.text() == "Select all"


# -- the d Anime Store --------------------------------------------------------


def test_a_redirect_answers_before_the_page_behind_it_is_asked(monkeypatch):
    """The server list said "Likely works" and the panel "Test failed": only the panel went on to
    the login page, which does not answer us."""
    asked = []

    def get(url, headers=None, follow=True, **kept):
        asked.append(follow)
        if follow:
            raise web.WebError("The login page does not answer")
        return web.Page(302, url, b"", "https://animestore.docomo.ne.jp/animestore/auth?x=1")

    monkeypatch.setattr(web, "get", get)
    assert services.ask(services.ALL["danime"])[0] == netflix.FULL
    assert asked == [False]


def test_an_unclear_redirect_is_followed(monkeypatch):
    service = dataclasses.replace(
        services.ALL["danime"],
        read=lambda answer: (netflix.FULL, "JP") if answer.body == b"yes" else (netflix.ERROR, ""),
    )
    monkeypatch.setattr(
        web,
        "get",
        lambda url, *a, follow=True, **k: (
            web.Page(200, url, b"yes") if follow else web.Page(302, url, b"", "https://x.example/")
        ),
    )
    assert services.ask(service) == (netflix.FULL, "JP")


# -- flags, and an empty start -------------------------------------------------


def test_countries_have_flags(win):
    codes = Path(system.asset("flags.txt")).read_text("ascii").split()
    needed = {code for service in services.ALL.values() for code in service.countries}
    assert needed <= set(codes)
    size = QSize(widgets.FLAG.width() * 3, widgets.FLAG.height() * 3)
    japan = widgets.flag("JP").pixmap(size).toImage()
    middle = japan.pixelColor(36, 24)
    assert middle.red() > 150 and middle.green() < 60  # The sun, so the sheet is read rightly.
    assert not widgets.flag("??").isNull()  # Empty, but as wide.
    win.show()
    win._set_servers(win.servers)
    box = win.simple.country_box
    assert box.itemIcon(0).isNull() and not box.itemIcon(1).isNull()


def test_the_globe_is_large_until_there_is_something_to_show(win):
    page = win.simple
    page._arrange(False)
    large = page.globe.width()
    shown = dict(message="", done=0, total=1, can_test=True, can_choose=True)
    page.show_choices([], [], [], testing=True, **shown)
    assert page.globe.width() < large and all(not card.isHidden() for card in page.waiting)
    page.show_choices([], [], [], testing=False, **shown)
    assert page.globe.width() == large and all(card.isHidden() for card in page.waiting)


# -- widths in the advanced view -----------------------------------------------


def test_columns_and_the_side_panel_keep_the_width_they_were_given(win):
    win.show()
    win.set_advanced(True)
    win.resize(1300, 760)
    page, saved = win.advanced, win.storage.settings
    until(lambda: page.split.width() > 800)
    assert not saved.column_widths and not saved.side_width  # Nothing the user did.
    country, ping = columns.INDEX["country"], columns.INDEX["ping"]
    page.table.frozen.horizontalHeader().resizeSection(country, 190)  # The one in front.
    page.table.horizontalHeader().resizeSection(ping, 130)
    assert page.table.columnWidth(country) == page.table.frozen.columnWidth(country) == 190
    assert saved.column_widths == {"country": 190, "ping": 130}
    page.set_servers(page.servers)  # New servers do not undo it.
    assert page.table.columnWidth(country) == 190 and page.table.columnWidth(ping) == 130
    left = page.split.width() - 420
    page.split.setSizes([left, 420])
    page.split.splitterMoved.emit(left, 1)  # As when the user does it.
    assert 380 < saved.side_width < 440
    wide = page.split.sizes()[1]
    win._build()  # As after choosing another language.
    win.resize(1300, 760)
    until(lambda: win.advanced.split.width() > 800)
    assert abs(win.advanced.split.sizes()[1] - wide) <= 2
    assert win.advanced.table.columnWidth(ping) == 130
    win.advanced._usual_widths()
    assert not saved.column_widths and not saved.side_width
    assert win.advanced.table.columnWidth(ping) < 130


# -- moving between the pictures of the simple view ----------------------------


@pytest.fixture
def styled(app):
    before = app.styleSheet()
    theme.apply(app, "light")
    yield
    app.setStyleSheet(before)


def test_choosing_a_country_moves_smoothly_and_leaves_nothing_behind(win, styled, fake, monkeypatch):
    fake.gate.clear()
    monkeypatch.setattr(globe, "_still", lambda: False)  # GitHub's computers ask for no animations.
    win.show()
    layer = win.simple.transition
    until(lambda: not layer.isVisible())
    choose(win, "JP")
    until(layer.isVisible)
    first, last = layer._before.ball, layer._after.ball
    assert first.width() > last.width() and first.center().x() > last.center().x()
    assert layer.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    until(lambda: not layer.isVisible())
    ball = win.simple.globe
    assert last.topLeft().toPoint() == ball.mapTo(win.simple, QPoint())  # No jump at the end.
    assert layer._before is layer._after is None and not ball.hollow
    offered = win.simple._offered.layout()
    assert offered.itemAtPosition(0, 1).widget().x() == 0  # At the left, not where it came from.
    monkeypatch.setattr(globe, "_still", lambda: True)  # As the user has asked Windows.
    fake.gate.set()
    until(lambda: win.cancel is None and win.simple.cards[0].isVisible())
    assert not layer.isVisible()


def test_the_list_of_countries_stays_inside_the_window(win, styled):
    win.show()
    box = win.simple.country_box
    box.clear()
    for number in range(60):
        box.addItem(widgets.flag("JP"), str(number))
    box.showPopup()
    popup = box.view().window()
    until(popup.isVisible)
    bottom = popup.mapToGlobal(popup.rect().bottomLeft()).y()
    assert popup.height() < 260 and bottom <= win.mapToGlobal(win.rect().bottomLeft()).y()
    box.hidePopup()
