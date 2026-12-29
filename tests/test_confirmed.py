"""Checks with the user's own account, and what is remembered and shared of them."""

import dataclasses
import json
import threading
import time

import pytest
from desk import app, choose, fake, marks, until, win  # noqa: F401
from fake_vpn import FakeVpn
from test_tunnel import BIG, NETFLIX_JAPAN, Farm, authority, config, site, trust  # noqa: F401

from immersionvpn.core import web
from immersionvpn.core.storage import Storage
from immersionvpn.finding import confirmed, netflix, services, signin, tester
from immersionvpn.finding.confirmed import DAY, Check, Confirmed
from immersionvpn.ui import accuracy
from immersionvpn.ui.settings import SettingsDialog

COOKIES = {"NetflixId": "secret-one", "SecureNetflixId": "secret-two"}
YES, NO = b'{"version": "1", "video": {"id": 1}}', b'{"name": "PathBoundError", "message": "x"}'
HERE = "192.0.2.77"


@pytest.fixture
def known(tmp_path):
    return Confirmed(Storage(tmp_path))


@pytest.fixture(autouse=True)
def without_waiting(monkeypatch):
    monkeypatch.setattr(netflix, "SETTLE", 0)


# -- the question itself --------------------------------------------------------


@pytest.mark.parametrize(
    "status, body, sees",
    [
        (200, YES, True),
        (200, NO, False),
        (200, b"{}", None),
        (200, b"<html>", None),
        (200, b'{"video": null}', None),
        (200, b"[]", None),
        (500, YES, None),
        (302, b"", None),
    ],
)
def test_reading_what_a_member_sees(status, body, sees):
    assert netflix.read_member(status, body) is sees


def test_an_ended_session_is_noticed():
    with pytest.raises(netflix.SignedOut):
        netflix.read_member(401, b"")


@pytest.mark.parametrize(
    "answers, sees",
    [
        ([YES, YES], True),
        ([NO, YES, YES], True),
        ([NO, NO, YES], False),
        ([YES, NO, NO, YES], False),  # Netflix has changed its mind.
        ([NO, NO, NO], None),  # Not even its own title: something else is wrong.
        ([b"", NO, YES], None),
        ([b"", YES, YES], True),
        ([YES, b"", NO, YES], None),
    ],
)
def test_asking_over_this_connection(monkeypatch, answers, sees):
    asked = []

    def get(url, headers, **_):
        asked.append(url)
        assert headers["Cookie"] == "NetflixId=secret-one; SecureNetflixId=secret-two"
        return web.Page(200, url, answers[len(asked) - 1])

    monkeypatch.setattr(web, "get", get)
    assert netflix.member(COOKIES) is sees
    assert len(asked) == len(answers)  # It stops as soon as the answer is known.


def test_profiles_and_choosing_one(monkeypatch):
    first, second = "A" * 26, "B" * 26
    text = (
        f'"profileName":"Jos\\u00e9 \\x26 \\"Co\\"","guid":"{first}","x":1,'
        f'"profileName":"進撃","guid":"{second}"'
    )
    assert netflix.read_profiles(text) == {first: 'José & "Co"', second: "進撃"}
    assert netflix.profile_of({"NetflixId": f"v%3D3%26pg%3D{first}%26ch%3Dx"}) == first
    assert netflix.profile_of({}) == ""

    def get(url, headers, **_):
        number = url.rpartition("=")[2]
        return web.Page(
            200,
            url,
            b"",
            cookies={"NetflixId": f"v%3D3%26pg%3D{second}", "other": "x"} if number == second else {},
        )

    monkeypatch.setattr(web, "get", get)
    entered = netflix.enter(COOKIES, second)
    assert netflix.profile_of(entered) == second and entered["SecureNetflixId"] == "secret-two"
    assert "other" not in entered
    with pytest.raises(web.WebError):  # Locked: Netflix leaves us in the old one.
        netflix.enter(COOKIES, first)


# -- what is remembered -----------------------------------------------------------


def test_what_is_known_expires(known):
    now = time.time()
    known.own = {
        ("netflix", "1.0.0.1", ""): Check(True, now - DAY + 60),
        ("netflix", "1.0.0.2", ""): Check(True, now - DAY - 60),
        ("netflix", "1.0.0.3", ""): Check(False, now - DAY - 60),
        ("netflix", "1.0.0.4", ""): Check(False, now - 3 * DAY - 60),
    }
    assert [known.look("netflix", f"1.0.0.{n}") for n in range(1, 6)] == [True, None, False, None, None]
    known.save()
    again = Confirmed(known._storage)
    assert set(again.own) == {("netflix", "1.0.0.1", ""), ("netflix", "1.0.0.3", "")}


def test_which_knowledge_counts_most(known):
    known.shared["netflix", HERE] = Check(True, time.time())
    assert known.apply("netflix", HERE, netflix.FULL) == netflix.CONFIRMED
    known.learn("netflix", HERE, False)  # The user's own account knows better.
    assert known.apply("netflix", HERE, netflix.FULL) == netflix.ORIGINALS
    assert known.apply("netflix", HERE, netflix.ERROR) == netflix.ERROR
    assert known.apply("netflix", "", netflix.FULL) == netflix.FULL


def test_a_server_that_fails_without_an_account_is_reported(known):
    known.shared["netflix", HERE] = Check(True, time.time())
    assert known.apply("netflix", HERE, netflix.ORIGINALS) == netflix.ORIGINALS
    assert known.look("netflix", HERE) is None and known._found == {("netflix", HERE): False}


def test_the_session_is_kept_apart_and_can_be_forgotten(known):
    known.signed_in("netflix", COOKIES, "Me")
    known.learn("netflix", HERE, True)
    known.finish()
    folder = known._storage.folder
    again = Confirmed(Storage(folder))
    assert again.account("netflix").cookies == COOKIES and again.account("netflix").profile == "Me"
    for path in folder.iterdir():
        if path.name != "accounts.json" and path.is_file():
            assert "secret-one" not in path.read_text("utf-8"), path
    again.ended("netflix")
    assert not again.account("netflix") and "netflix" in again.accounts
    again.sign_out("netflix")
    assert not again.own and not (folder / "accounts.json").exists()


@pytest.mark.skipif(not confirmed.system.WINDOWS, reason="Elsewhere the folder protects it")
def test_the_session_is_encrypted(known):
    known.signed_in("netflix", COOKIES, "Me")
    assert "secret-one" not in (known._storage.folder / "accounts.json").read_text("utf-8")


# -- several profiles ---------------------------------------------------------------

A, B, C = ("A" * 26, "B" * 26, "C" * 26)
NAMES = {A: "First", B: "Second", C: "<Third>"}


def session(number):
    return {"NetflixId": f"v%3D3%26pg%3D{number}", "SecureNetflixId": number}


def cycle(known, *chosen, cycling=True):
    known.signed_in("netflix", session(A), "First", dict(NAMES))
    known.use_profiles("netflix", list(chosen), cycling, {n: session(n) for n in chosen})


def test_one_profile_that_works_is_enough(known):
    cycle(known, A, B, C)
    assert known.seen_by("netflix", HERE) == []  # Nobody has looked.
    known.learn("netflix", HERE, False)
    assert known.look("netflix", HERE) is None and known.to_ask("netflix", HERE) == [B, C]
    known.learn("netflix", HERE, True, B)
    assert known.look("netflix", HERE) and known.settled("netflix", HERE)
    assert known.seen_by("netflix", HERE) == [("First", False), ("Second", True), ("<Third>", None)]
    known.finish()
    again = Confirmed(known._storage)
    assert again.seen_by("netflix", HERE) == known.seen_by("netflix", HERE)
    assert again.accounts == known.accounts
    cycle_off = again.accounts["netflix"]
    again.use_profiles("netflix", [A], False, {})
    assert again.look("netflix", HERE) is False and not again.seen_by("netflix", HERE)
    again.use_profiles("netflix", [B], False, {})  # What it saw before is not forgotten.
    account = again.account("netflix")
    assert again.look("netflix", HERE) and account.profile == "Second" and account.cookies == session(B)
    assert account is not cycle_off and account.chosen == [A, B, C]


def test_what_only_another_profile_saw_is_remembered(known, shared_list):
    cycle(known, A, B)
    known.learn("netflix", HERE, False, B)
    known.finish()
    assert Confirmed(known._storage).to_ask("netflix", HERE) == [A]
    assert not shared_list.got  # Only the main one tells others.


def test_all_profiles_refused(known):
    cycle(known, A, B)
    for number in (A, B):
        known.learn("netflix", HERE, False, number)
    assert known.look("netflix", HERE) is False and known.settled("netflix", HERE)


def test_what_others_say_with_several_profiles(known):
    cycle(known, A, B)
    known.shared["netflix", HERE] = Check(False, time.time())
    assert known.look("netflix", HERE) is None  # One of ours may work.
    known.shared["netflix", HERE] = Check(True, time.time())
    assert known.look("netflix", HERE) and not known.settled("netflix", HERE)  # But which?


def test_only_the_main_profile_tells_the_list(known):
    cycle(known, A, B)
    known.learn("netflix", HERE, False, B)
    assert not known._found and not known.account("netflix").strict
    known.learn("netflix", HERE, False, A)
    assert known._found == {("netflix", HERE): False} and known.account("netflix").strict


def test_the_account_of_an_earlier_version_is_understood(tmp_path):
    storage = Storage(tmp_path)
    storage.save_accounts(
        {"netflix": {"cookies": session(A), "profile": "Me", "strict": 5.0, "ended": False}}
    )
    storage.save_checks([["netflix", HERE, True, time.time()]])
    known = Confirmed(storage)
    account = known.account("netflix")
    assert account.number == A and account.asked() == [A] and account.name(A) == "Me"
    assert known.look("netflix", HERE) and not account.cycling


def test_connecting_leaves_the_account_alone_unless_the_user_wants_it(known, monkeypatch):
    def member(cookies):
        raise AssertionError("asked")

    monkeypatch.setattr(netflix, "member", member)
    cycle(known, A, B)
    assert known.over_connection("netflix", HERE, netflix.FULL, lambda: True) == netflix.FULL
    known.learn("netflix", HERE, True, B)  # What the test before found still counts.
    assert known.over_connection("netflix", HERE, netflix.FULL, lambda: True) == netflix.CONFIRMED


def test_over_a_connection_all_profiles_are_asked(known, monkeypatch):
    cycle(known, A, B, C)
    known._storage.settings.account_on_connect = True
    monkeypatch.setattr(
        netflix, "member", lambda cookies: {A: False, B: True, C: True}[netflix.profile_of(cookies)]
    )
    assert known.over_connection("netflix", HERE, netflix.FULL, lambda: True) == netflix.CONFIRMED
    assert [works for _, works in known.seen_by("netflix", HERE)] == [False, True, True]


# -- the shared list --------------------------------------------------------------


@pytest.fixture
def shared_list(monkeypatch):
    """Stands in for the list."""

    class List:
        answer, got = {"checks": []}, []

        def get(self, url, headers=None, data=None, **options):
            assert url == "https://list.test/v1/checks"
            if data:
                assert options["method"] == "POST"
                self.got.append(json.loads(data)["checks"])
            return web.Page(200, url, json.dumps(self.answer).encode())

    fake = List()
    fake.got = []
    monkeypatch.setattr(confirmed, "LIST_URL", "https://list.test")
    monkeypatch.setattr(web, "get", fake.get)
    return fake


def test_reading_the_shared_list(known, shared_list):
    shared_list.answer = {
        "checks": [
            ["netflix", HERE, 1, 60],
            ["netflix", "192.0.2.78", 0, 2 * DAY],
            ["netflix", "192.0.2.79", 1, 2 * DAY],  # Too old, whoever sent it.
            ["other", "192.0.2.80", 1, 5],
            ["netflix", "<b>", 1, 5],
            ["netflix", "192.0.2.81", 7, 5],
            ["netflix", "192.0.2.82", 1, -5],
            ["netflix", "192.0.2.83", 1, "5"],
            [],
            None,
            5,
        ]
    }
    known.fetch()
    assert known.look("netflix", HERE) is True and known.look("netflix", "192.0.2.78") is False
    assert [known.look("netflix", f"192.0.2.{n}") for n in range(79, 84)] == [None] * 5
    before = known.shared
    shared_list.answer = "nonsense"
    known.fetch()  # Not asked again so soon.
    known._next_look = 0
    known.fetch()
    assert known.shared is before


def test_only_a_strict_profile_says_that_something_works(known, shared_list):
    known.signed_in("netflix", COOKIES, "Me")
    known.learn("netflix", HERE, True)
    known.finish()
    assert not shared_list.got  # It may be one that Netflix refuses nothing.
    known.learn("netflix", "192.0.2.78", False)
    known.finish()
    known.learn("netflix", "192.0.2.79", True)
    known.finish()
    assert shared_list.got == [
        [{"service": "netflix", "ip": "192.0.2.78", "works": False}],
        [{"service": "netflix", "ip": "192.0.2.79", "works": True}],
    ]
    assert "secret" not in json.dumps(shared_list.got) and "Me" not in json.dumps(shared_list.got)
    known._storage.settings.share_checks = False
    known.learn("netflix", "192.0.2.80", False)
    known.finish()
    assert len(shared_list.got) == 2


@pytest.mark.parametrize("trouble", [None, 429, 503, 1027])
def test_a_list_that_is_offline(known, shared_list, monkeypatch, trouble):
    shared_list.answer = {"checks": [["netflix", HERE, 1, 60]]}
    known.fetch()
    asked = []

    def offline(url, *_, **options):
        asked.append(options.get("data"))
        if trouble is None:
            raise web.WebError("timed out")
        return web.Page(trouble, url, b"<html>Error 1027: this website has been temporarily rate limited")

    monkeypatch.setattr(web, "get", offline)
    known._next_look = 0
    known.fetch()
    known.fetch()
    assert len(asked) == 1  # One that hangs must not delay each test.
    assert known.look("netflix", HERE) is True  # What was known stays.
    known.learn("netflix", "192.0.2.78", False)
    known.finish()
    assert known.look("netflix", "192.0.2.78") is False
    # It is told with the next test, once.
    monkeypatch.setattr(web, "get", shared_list.get)
    known.finish()
    known.finish()
    assert shared_list.got == [[{"service": "netflix", "ip": "192.0.2.78", "works": False}]]


def test_what_could_not_be_told_for_long_is_dropped(known, shared_list):
    known._unsent = {("netflix", HERE): confirmed.Check(False, time.time() - 7 * 3600)}
    known.finish()
    assert not shared_list.got


# -- the tester, against whole fake servers ---------------------------------------


def member_pages(address, licensed, original=YES, status=200):
    trace = {"/trace": (200, {}, f"ip={address}\nloc=JP\n".encode())}
    asked = "/nq/website/memberapi/release/metadata?movieid="
    return {
        **NETFLIX_JAPAN,
        **trace,
        f"{asked}70143836": (status, {}, licensed),
        f"{asked}81280792": (status, {}, licensed),
        f"{asked}80018499": (status, {}, original),
    }


def as_member(request):
    return "memberapi" in request


@pytest.fixture
def check(authority, site, servers, known, monkeypatch):
    monkeypatch.setattr(tester, "ACCOUNT_PAUSE", 0)
    known.signed_in("netflix", COOKIES, "Me")

    def run(pages, **options):
        fakes = [FakeVpn(authority, each) for each in pages]
        tested = [
            dataclasses.replace(
                servers[0], hostname=f"s{number}", ip=f"192.0.2.{number}", config=config(authority, port)
            )
            for number, port in enumerate(Farm(fakes).ports)
        ]
        results = {}
        tester.run(
            tested,
            tester.Options(
                (services.NETFLIX,), speed=False, quick=True, seconds=5, confirmed=known, **options
            ),
            lambda server, result: results.__setitem__(server.hostname, result),
            threading.Event(),
        )
        return (
            [results[s.hostname].services["netflix"][0] for s in tested],
            [sum(map(as_member, each.requests)) for each in fakes],
        )

    return run


def test_members_are_refused_where_visitors_are_not(check, known):
    found, asked = check([member_pages("192.0.2.1", NO), member_pages("192.0.2.2", YES)])
    assert found == [netflix.ORIGINALS, netflix.CONFIRMED] and asked == [3, 2]
    assert known.look("netflix", "192.0.2.1") is False and known.look("netflix", "192.0.2.2")
    assert not known.checking
    found, asked = check([member_pages("192.0.2.1", NO), member_pages("192.0.2.2", YES)])
    assert found == [netflix.ORIGINALS, netflix.CONFIRMED] and asked == [0, 0]  # It is known.


def test_no_more_servers_are_checked_than_allowed(check, known):
    found, asked = check([member_pages(f"192.0.2.{n}", NO) for n in range(1, 6)], account_checks=2)
    assert sorted(found) == [netflix.FULL] * 3 + [netflix.ORIGINALS] * 2
    assert sorted(asked) == [0, 0, 0, 3, 3]
    known.own = {("netflix", f"198.51.100.{n}", ""): Check(False, time.time()) for n in range(10)}
    _, asked = check([member_pages("192.0.2.9", NO)], account_checks=2)
    assert asked == [0]  # Five tests' worth in one day.


def test_three_that_work_are_enough(check):
    found, asked = check([member_pages(f"192.0.2.{n}", YES) for n in range(1, 6)])
    assert found.count(netflix.CONFIRMED) == 3 and sum(asked) == 6


def test_one_question_for_servers_that_share_an_address(check):
    found, asked = check([member_pages("192.0.2.1", NO)] * 2)
    assert found == [netflix.ORIGINALS] * 2 and sorted(asked) == [0, 3]


def test_an_unclear_answer_is_not_remembered(check, known):
    found, _ = check([member_pages("192.0.2.1", b"<html>")])
    assert found == [netflix.FULL] and not known.own


def test_an_ended_session_stops_the_checks(check, known):
    found, asked = check([member_pages(f"192.0.2.{n}", b"", status=401) for n in (1, 2)])
    assert found == [netflix.FULL] * 2 and sum(asked) == 1
    assert not known.account("netflix") and "netflix" in known.accounts and not known.own


def test_profiles_are_tried_until_one_works(check, known, monkeypatch):
    asked = []

    async def member_through(tunnel, cookies):
        asked.append(netflix.profile_of(cookies))
        return asked[-1] == B

    monkeypatch.setattr(netflix, "member_through", member_through)
    cycle(known, A, B, C)
    assert check([member_pages("192.0.2.1", NO)])[0] == [netflix.CONFIRMED] and asked == [A, B]
    known.use_profiles("netflix", [A, C], True, {})
    # The first is known to be refused here, so only the other one is asked.
    assert check([member_pages("192.0.2.1", NO)])[0] == [netflix.ORIGINALS] and asked == [A, B, C]


def test_all_profiles_are_tried_if_the_user_wants_that(check, known, monkeypatch):
    asked = []

    async def member_through(tunnel, cookies):
        asked.append(netflix.profile_of(cookies))
        return asked[-1] == A

    monkeypatch.setattr(netflix, "member_through", member_through)
    cycle(known, A, B, C)
    assert check([member_pages("192.0.2.1", NO)])[0] == [netflix.CONFIRMED] and asked == [A]
    known._storage.settings.first_profile_only = False
    for _ in range(2):  # The first is known already, and the second time all are.
        found, _ = check([member_pages("192.0.2.1", NO)], first_profile_only=False)
        assert found == [netflix.CONFIRMED] and asked == [A, B, C]
    assert [works for _, works in known.seen_by("netflix", "192.0.2.1")] == [True, False, False]


def test_it_is_found_out_which_profile_works_where_others_were_let_in(check, known, monkeypatch):
    async def member_through(tunnel, cookies):
        return False

    monkeypatch.setattr(netflix, "member_through", member_through)
    cycle(known, A, B)
    known.shared["netflix", "192.0.2.1"] = Check(True, time.time())
    assert check([member_pages("192.0.2.1", NO)])[0] == [netflix.ORIGINALS]


def test_confirmed_servers_come_first(servers):
    def result(status, speed):
        return tester.TestResult(
            status=tester.OK, ping=100, speed=speed, services={"netflix": [status, "JP"]}
        )

    first, second, third = servers[0], servers[2], servers[3]
    results = {
        first.key: result(netflix.ORIGINALS, 90),
        second.key: result(netflix.CONFIRMED, 15),
        third.key: result(netflix.FULL, 40),
    }
    assert tester.rank([first, second, third], results, [services.NETFLIX]) == [second, third, first]


def test_servers_that_share_an_address_come_later_while_nothing_is_sure(servers):
    first, second = servers[0], servers[2]
    results = {
        server.key: tester.TestResult(
            status=tester.OK,
            ping=100,
            speed=speed,
            address=address,
            services={"netflix": [netflix.FULL, "JP"]},
        )
        for server, speed, address in ((first, 40, "192.0.2.200"), (second, 20, second.ip))
    }
    assert tester.rank([first, second], results, [services.NETFLIX]) == [second, first]
    for result in results.values():
        result.services["netflix"] = [netflix.CONFIRMED, "JP"]
    assert tester.rank([first, second], results, [services.NETFLIX]) == [first, second]


# -- the window -------------------------------------------------------------------


@pytest.fixture
def netflix_site(monkeypatch):
    """Netflix as the dialog sees it, once somebody has signed in."""
    asked = []
    monkeypatch.setattr(signin, "sign_in", lambda *a: dict(COOKIES))
    monkeypatch.setattr(netflix, "profiles", lambda cookies: {"A" * 26: "First", "B" * 26: "Second"})
    monkeypatch.setattr(netflix, "enter", lambda cookies, number: {**cookies, "in": number})
    monkeypatch.setattr(netflix, "sign_out", lambda cookies: asked.append(cookies))
    return asked


def test_signing_in_tests_again_with_the_account(win, fake, netflix_site, monkeypatch):
    choose(win, "JP")
    until(lambda: not win.cancel)
    button = win.simple.accuracy_button
    assert button.isVisible() and button.text() == "Increase test accuracy"
    before = len(fake.calls)

    def go_through(dialog):
        dialog.checks.setValue(3)
        dialog.share.setChecked(False)
        dialog.go_on.click()
        until(lambda: dialog.page == 2)
        dialog.profile.setCurrentIndex(1)
        dialog.go_on.click()
        until(dialog.result)
        return dialog.result()

    monkeypatch.setattr(accuracy.AccuracyDialog, "exec", go_through)
    button.click()
    account = win.confirmed.account("netflix")
    assert account.profile == "Second" and account.cookies["in"] == "B" * 26
    assert win.storage.settings.account_checks == 3 and not win.storage.settings.share_checks
    until(lambda: len(fake.calls) > before and not win.cancel)
    assert fake.options.confirmed is win.confirmed and fake.options.account_checks == 3
    assert not button.isVisible()
    win.confirmed.ended("netflix")
    win.refresh()
    assert button.isVisible() and button.text() == "Sign in to Netflix again"
    win.storage.settings.services.remove("netflix")
    win.refresh()
    assert not button.isVisible()


def test_what_goes_wrong_while_signing_in_is_said(win, netflix_site, monkeypatch):
    def closed(*_):
        raise signin.SignInError(signin.CLOSED)

    dialog = accuracy.AccuracyDialog(win.storage, win.confirmed, win)
    monkeypatch.setattr(signin, "sign_in", closed)
    dialog.go_on.click()
    until(lambda: dialog.page == 0)
    assert dialog.problem.text() == signin.CLOSED and dialog.go_on.isEnabled()
    monkeypatch.setattr(signin, "sign_in", lambda *a: dict(COOKIES))

    def locked(*_):
        raise web.WebError("locked")

    monkeypatch.setattr(netflix, "enter", locked)
    dialog.go_on.click()
    until(lambda: dialog.page == 2)
    assert dialog.problem.isHidden()
    dialog.go_on.click()
    until(lambda: dialog.go_on.isEnabled())
    assert "PIN" in dialog.problem.text() and not win.confirmed.accounts
    dialog.reject()
    assert dialog._cancel.is_set()


def test_signing_out_in_the_settings(win, netflix_site):
    win.confirmed.signed_in("netflix", COOKIES, "Me")
    dialog = SettingsDialog(win.storage, win, "testing", win.confirmed)
    assert "Me" in dialog.account.text() and dialog.account_button.text() == "Sign out"
    dialog.account_button.click()
    assert not win.confirmed.accounts and dialog.account_button.text() == "Increase test accuracy"
    until(lambda: netflix_site == [COOKIES])  # Netflix ends the session, too.


def test_the_account_can_be_turned_off_and_stays_signed_in(known, monkeypatch):
    cycle(known, A, B)
    settings = known._storage.settings
    settings.account_on_connect = True
    known.learn("netflix", HERE, True)
    known.shared["netflix", "192.0.2.78"] = Check(True, time.time())
    asked = []
    monkeypatch.setattr(netflix, "member", lambda cookies: asked.append(cookies))
    settings.use_account = False
    assert known.account("netflix") is None and known.signed("netflix")
    assert known.over_connection("netflix", HERE, netflix.FULL, lambda: True) == netflix.FULL and not asked
    assert known.look("netflix", HERE) is None and not known.seen_by("netflix", HERE)
    assert known.look("netflix", "192.0.2.78") is True  # What others saw still counts.
    known.save()
    again = Confirmed(Storage(known._storage.folder))  # Nothing is lost.
    assert again.account("netflix").asked() == [A, B] and again.look("netflix", HERE) is True


def test_turning_the_account_off_in_the_settings(win, fake, netflix_site, monkeypatch):
    win.confirmed.signed_in("netflix", session(A), "First", dict(NAMES))
    choose(win, "JP")
    until(lambda: not win.cancel)
    assert win.simple.profile_menu.isVisible()

    def turn(on):
        def answer(dialog):
            dialog.use_account.setChecked(on)
            for name in ("account_checks", "first_profile_only", "account_on_connect"):
                assert dialog._boxes[name].isEnabled() == on
            assert dialog.profile_menu.isEnabled() == on and "First" in dialog.account.text()
            assert dialog.account_button.isEnabled() and dialog.account_button.text() == "Sign out"
            dialog._save()
            return True

        monkeypatch.setattr(SettingsDialog, "exec", answer)
        tests = len(fake.calls)
        win.open_settings("testing")
        until(lambda: len(fake.calls) > tests and not win.cancel)

    turn(False)
    assert not win.simple.profile_menu.isVisible() and not win.simple.accuracy_button.isVisible()
    assert win.confirmed.signed("netflix") and not netflix_site
    turn(True)
    assert win.simple.profile_menu.isVisible() and win.confirmed.account("netflix").profile == "First"


def test_without_an_account_the_switch_changes_nothing_else(win):
    dialog = SettingsDialog(win.storage, win, "testing", win.confirmed)
    assert dialog.use_account.isChecked() and dialog.account_button.isEnabled()
    dialog.use_account.setChecked(False)
    assert not dialog.account_button.isEnabled() and not dialog.account.isEnabled()
    dialog.use_account.setChecked(True)
    assert dialog.account_button.isEnabled() and dialog.account_button.text() == "Increase test accuracy"


def test_a_member_check_over_a_connection_that_has_ended_does_not_count(known, monkeypatch):
    monkeypatch.setattr(netflix, "member", lambda cookies: False)
    known._storage.settings.account_on_connect = True
    known.signed_in("netflix", COOKIES, "Me")
    assert known.over_connection("netflix", HERE, netflix.FULL, lambda: False) == netflix.FULL
    assert not known.own
    assert known.over_connection("netflix", HERE, netflix.FULL, lambda: True) == netflix.ORIGINALS
    assert known.look("netflix", HERE) is False


def open_menu(menu):
    menu.list.aboutToShow.emit()
    return menu


def close_menu(menu):
    menu.list.aboutToHide.emit()
    until(lambda: not menu._busy)


def test_choosing_other_profiles(win, fake, netflix_site, monkeypatch):
    entered, warned = [], []

    def enter(cookies, number):
        entered.append(number)
        if number == C:
            raise web.WebError("locked")
        return session(number)

    monkeypatch.setattr(netflix, "enter", enter)
    monkeypatch.setattr(accuracy.QMessageBox, "warning", lambda *a: warned.append(a[-1]))
    win.confirmed.signed_in("netflix", session(A), "First", dict(NAMES))
    choose(win, "JP")
    until(lambda: not win.cancel)
    menu, tests = win.simple.profile_menu, len(fake.calls)
    assert menu.isVisible() and "First" in menu.text()
    assert not open_menu(menu).all.isVisible()
    close_menu(menu)
    assert not entered and len(fake.calls) == tests  # Nothing was changed.

    open_menu(menu).items[B].trigger()  # Another one instead.
    close_menu(menu)
    assert win.confirmed.account("netflix").asked() == [B] and "Second" in menu.text()
    until(lambda: len(fake.calls) > tests and not win.cancel)

    open_menu(menu).cycle.trigger()  # At first all are ticked.
    assert menu.all.isVisible() and all(item.isChecked() for item in menu.items.values())
    menu.all.trigger()
    assert not any(item.isChecked() for item in menu.items.values())
    menu.all.trigger()
    close_menu(menu)
    account = win.confirmed.account("netflix")
    assert account.cycling and account.asked() == [B, A] and entered == [B, C]
    assert len(warned) == 1 and "<Third>" in warned[0]
    assert "2" in menu.text() and "3" in menu.text()

    open_menu(menu).items[A].trigger()
    close_menu(menu)
    assert win.confirmed.account("netflix").asked() == [B]


def test_a_menu_with_nothing_ticked_changes_nothing(win, netflix_site):
    cycle(win.confirmed, A, B)
    before, menu = win.confirmed.account("netflix"), win.simple.profile_menu
    open_menu(menu)
    for number in (A, B):
        menu.items[number].trigger()
    close_menu(menu)
    assert win.confirmed.account("netflix") is before


def test_profiles_are_looked_up_for_an_account_of_an_earlier_version(win, netflix_site):
    win.confirmed.signed_in("netflix", session(A), "First")
    menu = open_menu(win.simple.profile_menu)
    assert not menu.items
    until(lambda: menu.items)
    assert list(menu.items) == [A, B] and menu.items[A].isChecked()


def test_the_list_of_profiles_can_be_refreshed(win, netflix_site, monkeypatch):
    cycle(win.confirmed, A, B)
    menu, sent = open_menu(win.simple.profile_menu), {A: "Renamed", C: "New"}  # B was deleted.
    monkeypatch.setattr(netflix, "profiles", lambda cookies: sent)
    menu.again.trigger()
    assert not menu.again.isEnabled()
    until(lambda: not menu._asked)
    assert list(menu.items) == [A, C] and menu.again.isEnabled()
    assert menu.items[A].isChecked() and not menu.items[C].isChecked()
    assert win.confirmed.account("netflix").profiles == sent
    sent = {}  # Without an answer, the list stays.
    menu.again.trigger()
    until(lambda: not menu._asked)
    assert list(menu.items) == [A, C]
    assert any("did not show your profiles" in each.text() for each in menu.list.actions())


def test_the_profiles_are_listed_when_pointing_at_netflix(win, fake):
    cycle(win.confirmed, A, B, C)
    win.confirmed.learn("netflix", "192.0.2.50", False, A)
    win.confirmed.learn("netflix", "192.0.2.50", True, B)
    choose(win, "JP")
    until(lambda: not win.cancel)
    for result in win.storage.results.values():
        result.address, result.services["netflix"] = "192.0.2.50", [netflix.CONFIRMED, "JP"]
    win.refresh()
    tips = [each.toolTip() for each in win.simple.cards[0].services.labels if each.text() == "✓ Netflix"]
    assert len(tips) == 1 and "✕</span>&nbsp; First" in tips[0] and "✓</span>&nbsp; Second" in tips[0]
    assert "–</span>&nbsp; &lt;Third&gt; (not checked)" in tips[0]
    assert [each.text() for each in win.simple.cards[0].services.labels if each.font().underline()] == [
        "✓ Netflix"
    ]
    win.confirmed.use_profiles("netflix", [B], False, {})
    win.refresh()
    assert not any(
        "First" in each.toolTip() or each.font().underline() for each in win.simple.cards[0].services.labels
    )
