"""Hosting a server: what guests can and cannot do, the public list, and the host view."""

import asyncio
import base64
import dataclasses
import errno
import ipaddress
import json
import os
import socket
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from desk import app, connect, fake, until, win  # noqa: F401
from PyQt6.QtCore import QPoint, QSize, Qt
from PyQt6.QtTest import QTest

from immersionvpn.core import web
from immersionvpn.core.storage import Storage
from immersionvpn.finding import sources
from immersionvpn.hosting import directory, guests, host, relay, router
from immersionvpn.ui import hosting, motion
from immersionvpn.vpn import engine, helper, inbound
from immersionvpn.vpn.config import ServerConfig
from immersionvpn.vpn.traffic import Stream
from immersionvpn.vpn.tunnel import TunnelError
from immersionvpn.vpn.wireguard import GUEST, WireGuardTunnel

HERE = ipaddress.IPv4Address("127.0.0.1").packed


def new_key():
    return base64.b64encode(X25519PrivateKey.generate().private_bytes_raw()).decode()


# -- what guests can do -------------------------------------------------------


class Place:
    """A server for guests, and a website that sends back everything."""

    def __init__(self, most=5, speed=1000, allowed=lambda *a: True, lose=lambda number: False):
        self.identity = directory.Identity("ab" * 32, new_key())
        self.notes, self.met = [], []
        self.server = guests.GuestServer(self.identity.key, most, speed, allowed, self.notes.append)
        self._lose, self._sent = lose, 0

    async def __aenter__(self):
        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(lambda: self.server, local_addr=("127.0.0.1", 0))
        self.port = transport.get_extra_info("sockname")[1]
        send = transport.sendto

        class Lossy:
            def __getattr__(_, name):
                return getattr(transport, name)

            def sendto(_, data, address):
                self._sent += 1
                if not self._lose(self._sent):
                    send(data, address)

        self.server.transport = Lossy()

        async def echo(reader, writer):
            self.met.append(writer)
            try:
                while data := await reader.read(65536):
                    writer.write(data)
                    await writer.drain()
                writer.write(b"THE END")
                writer.close()
            except OSError:
                pass

        self.site = await asyncio.start_server(echo, "127.0.0.1", 0)
        self.site_port = self.site.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_):
        self.server.close()
        self.site.close()

    def config(self, **changes):
        return dataclasses.replace(
            ServerConfig(
                host="127.0.0.1",
                port=self.port,
                proto="wireguard",
                cipher="CHACHA20-POLY1305",
                auth="",
                ca=self.identity.public,
                key=new_key(),
                addresses=(GUEST,),
            ),
            **changes,
        )

    async def call(self, tunnel, port=0):
        stream = Stream(tunnel, HERE, port or self.site_port)
        await stream.connect()
        return stream


async def read(stream, size):
    data = b""
    while len(data) < size:
        more = await stream.read()
        assert more, "ended early"
        data += more
    return data


def run(work, seconds=20):
    async def limited():
        async with asyncio.timeout(seconds):
            await work()

    asyncio.run(limited())


@pytest.mark.parametrize("lose", [lambda n: False, lambda n: n > 5 and n % 23 == 0])
def test_what_a_guest_sends_and_gets_is_complete(lose):
    async def work():
        async with Place(lose=lose) as place, WireGuardTunnel(place.config()) as tunnel:
            stream = await place.call(tunnel)
            sent = os.urandom(400_000)
            for at in range(0, len(sent), 40_000):
                stream.send(sent[at : at + 40_000])
                assert await read(stream, 40_000) == sent[at : at + 40_000]
            assert place.server.count == 1 and place.server.up > 400_000 < place.server.down

    run(work)


def test_a_guest_leaves_at_once_when_it_says_goodbye():
    """A test of the server must not take up a place for longer than it runs."""

    async def work():
        async with Place() as place:
            async with WireGuardTunnel(place.config()) as tunnel:
                await place.call(tunnel)
                assert place.server.count == 1
            await asyncio.sleep(0.1)
            assert not place.server.count and not place.server._known
            assert "came" in place.notes[0] and "left" in place.notes[1]

    run(work)


@pytest.mark.parametrize(
    "address, kind, port, may",
    [
        ("93.184.216.34", 6, 443, True),
        ("93.184.216.34", 17, 53, True),
        ("93.184.216.34", 6, 25, False),
        ("192.168.1.1", 6, 80, False),
        ("10.0.0.1", 17, 53, False),
        ("172.16.4.4", 6, 80, False),
        ("127.0.0.1", 6, 80, False),
        ("169.254.169.254", 6, 80, False),
        ("100.64.0.1", 6, 80, False),
        ("224.0.0.251", 17, 5353, False),
        ("239.255.255.250", 17, 1900, False),
        ("255.255.255.255", 17, 67, False),
        ("0.0.0.0", 6, 80, False),
        ("8.8.4.4", 6, 443, False),
    ],
)
def test_guests_never_reach_the_home_network(address, kind, port, may):
    own = frozenset({ipaddress.IPv4Address("8.8.4.4").packed})  # The router, seen from outside.
    assert relay.may_reach(ipaddress.IPv4Address(address).packed, kind, port, own) is may


def test_a_forbidden_connection_is_refused_and_never_made():
    async def work():
        async with Place(allowed=relay.may_reach) as place:
            async with WireGuardTunnel(place.config()) as tunnel:
                with pytest.raises(TunnelError):
                    await place.call(tunnel)
                tunnel._send_ip(17, HERE, struct.pack("!HHHH", 5000, place.site_port, 9, 0) + b"x", 6)
                await asyncio.sleep(0.1)
                assert not place.met
                assert not next(iter(place.server.guests.values())).relay.datagrams

    run(work)


def test_strange_packets_do_no_harm():
    async def work():
        async with Place() as place:
            tunnel = WireGuardTunnel(place.config())
            tunnel._packets([])
            async with tunnel:
                for packet in (
                    b"\x45",
                    b"\x45" + bytes(27),
                    b"\x4f" + os.urandom(40),
                    b"\x46" + bytes(19) + b"\xff" * 20,
                    bytes([0x45, 0, 0, 40, 0, 0, 0x20, 0, 64, 6]) + bytes(30),
                    *(
                        b"\x45\0\0\x30\0\0\0\0\x40" + bytes([kind]) + os.urandom(38)
                        for kind in (6, 17)
                        for _ in range(300)
                    ),
                ):
                    tunnel._send_data(packet)
                await asyncio.sleep(0.2)
                for data in (b"", b"\1\0\0\0" + bytes(144), b"\4\0\0\0" + os.urandom(60), b"\4\0\0\0"):
                    place.server.datagram_received(data, ("192.0.2.1", 5))
                stream = await place.call(tunnel)  # It still works.
                stream.send(b"hello")
                assert await read(stream, 5) == b"hello"
                assert place.server.count == 1

    run(work)


def test_a_recorded_packet_is_not_taken_twice():
    async def work():
        async with Place() as place, WireGuardTunnel(place.config()) as tunnel:
            await place.call(tunnel)
            keys = next(iter(place.server._known.values()))
            assert keys.is_new(10_000) and not keys.is_new(10_000)
            assert keys.is_new(9_000) and not keys.is_new(9_000)
            assert not keys.is_new(10_000 - guests._MEMORY)  # Too old to know.

    run(work)


def test_only_who_knows_the_server_gets_an_answer():
    async def work():
        async with Place() as place:
            with pytest.raises(TunnelError):
                async with asyncio.timeout(8):
                    async with WireGuardTunnel(
                        place.config(ca=directory.Identity("cd" * 32, new_key()).public)
                    ):
                        pass
            assert not place.server.guests and not place.server._waiting

    run(work)


def test_places_are_limited_but_a_test_still_gets_in(monkeypatch):
    server = guests.GuestServer(new_key(), 2, 10, lambda *a: True)
    now = time.monotonic()

    def guest(number, seconds):
        one = guests._Guest(server, (f"192.0.2.{number}", 1))
        one.since = now - seconds
        server.guests[bytes([number])] = one

    guest(1, 100)
    assert server._has_room(b"new", "192.0.2.9", now)
    guest(2, 100)
    assert not server._has_room(b"new", "192.0.2.9", now)  # Two are staying.
    assert server._has_room(b"\1", "192.0.2.1", now)  # One of them renews its keys.
    server.guests.clear()
    for number in range(6):
        guest(number, 1)
    assert not server._has_room(b"new", "192.0.2.9", now)
    server.guests.clear()
    for number in range(3):
        guest(number, 1)
        server.guests[bytes([number])].address = "192.0.2.1", number
    assert not server._has_room(b"new", "192.0.2.1", now)  # Not all places for one address.


def test_the_speed_is_kept():
    async def work():
        pace = relay.Pace(8)  # A million bytes per second.
        began = time.monotonic()
        for _ in range(10):
            await pace.wait(50_000)
        assert 0.35 < time.monotonic() - began < 1.0
        for _ in range(8):
            pace._count(50_000)
        assert not pace.lets(1000)

    run(work)


# -- the public list ----------------------------------------------------------


class List:
    """Stands in for the list."""

    def __init__(self):
        self.answers, self.asked, self.entries = [], [], []
        place = self

        class Handler(BaseHTTPRequestHandler):
            def _do(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                place.asked.append(
                    (
                        self.command,
                        self.path,
                        self.headers["Authorization"],
                        json.loads(body) if body else None,
                    )
                )
                status, data = 200, {"servers": place.entries}
                if self.command != "GET":
                    status, data = (
                        (200, {})
                        if self.command == "DELETE"
                        else place.answers.pop(0)
                        if place.answers
                        else (200, {"ip": "198.51.100.7"})
                    )
                text = json.dumps(data).encode() if not isinstance(data, bytes) else data
                self.send_response(status)
                self.send_header("Content-Length", str(len(text)))
                self.end_headers()
                self.wfile.write(text)

            do_GET = do_PUT = do_DELETE = _do

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.address = f"http://127.0.0.1:{self.server.server_port}"

    @property
    def kinds(self):
        return [kind for kind, *_ in self.asked]


@pytest.fixture
def public(monkeypatch):
    place = List()
    monkeypatch.setenv("YABAI_LIST", place.address + "/")
    monkeypatch.setattr(host, "EVERYWHERE", "127.0.0.1")
    monkeypatch.setattr(router, "find", lambda here: None)
    for name in ("open_port", "close_port"):  # No test may change this computer.
        monkeypatch.setattr(inbound, name, lambda *a: None)
    yield place
    place.server.shutdown()


ENTRY = {
    "id": "0123456789abcdef",
    "ip": "93.184.216.34",
    "port": 51000,
    "key": "",
    "country": "JP",
    "guests": 2,
    "most": 5,
    "speed": 20,
    "up": 3600,
}


def test_hosts_become_servers_made_of_checked_values(public):
    key = directory.Identity("ab" * 32, new_key()).public
    good = {**ENTRY, "key": key}
    public.entries = [
        good,
        *(
            {**good, **bad}
            for bad in (
                {"ip": "192.168.1.1"},
                {"ip": "example.com"},
                {"port": "51000"},
                {"port": 0},
                {"port": 70000},
                {"key": "x\nPostUp = calc"},
                {"key": None},
                {"country": "J\n"},
                {"id": "../x"},
                {"id": 5},
                {"speed": "fast"},
            )
        ),
        {},
        "text",
        None,
    ]
    (server,) = directory.listed()
    assert server.hostname == "community-01234567" and server.source == sources.COMMUNITY.key
    assert server.country_code == "JP" and server.speed_mbps == 20 and server.sessions == 2
    assert server.config.ca == key and server.config.addresses == (GUEST,)
    (other,) = directory.listed()
    assert other.config.key != server.config.key  # A host cannot recognise who comes again.


def test_the_community_is_offered_only_with_a_list(public, monkeypatch):
    assert sources.COMMUNITY in sources.optional()
    monkeypatch.delenv("YABAI_LIST")
    monkeypatch.setattr(directory, "LIST_URL", "")
    assert sources.COMMUNITY not in sources.optional() and directory.listed() == []


@pytest.mark.parametrize(
    "answer", [None, b"<html>Error 1027", b"[]", b'{"servers": null}', b'{"servers": [7]}']
)
def test_other_servers_are_found_while_the_list_is_offline(public, monkeypatch, tmp_path, answer):
    if answer is None:
        public.server.shutdown()
        public.server.server_close()
    else:
        monkeypatch.setattr(directory.web, "get", lambda url, **_: directory.web.Page(200, url, answer))
    storage = Storage(tmp_path)
    storage.settings.sources = (directory.SOURCE,)
    storage.settings.use_mirrors = False
    monkeypatch.setattr(sources, "gate", lambda _: ["a server"])
    found = {}
    sources.collect(storage, lambda each: found.update([each]))
    assert found.pop(sources.GATE) == ["a server"]
    assert not any(found.values())


def test_the_answer_to_the_list_needs_the_secret():
    """The same sum as the list does."""
    line = b"YABAI1 " + b"0" * 32 + b"\n"
    assert len(directory.answer("a" * 64, line)) == 65
    assert directory.answer("a" * 64, line) != directory.answer("b" * 64, line)
    for wrong in (b"", b"GET / HTTP/1.1\r\n", b"YABAI1 xyz\n", b"YABAI1 " + b"0" * 33 + b"\n"):
        assert directory.answer("a" * 64, wrong) == b""


def plan(tmp_path, **changes):
    return host.Plan(
        **{
            "identity": directory.Identity.new(),
            "port": host.choose_port(),
            "most": 3,
            "speed": 20,
            "diary": tmp_path / "guests.log",
            **changes,
        }
    )


def wait_for(one, *states):
    until = time.monotonic() + 10
    while one.status.state not in states:
        assert time.monotonic() < until, one.status
        time.sleep(0.01)


def test_a_host_is_listed_and_leaves(public, tmp_path):
    rules = []
    one = host.Host(plan(tmp_path, rules=lambda task, port=0: rules.append((task, port))))
    one.start()
    wait_for(one, host.LISTED)
    status = one.count()
    assert status.address == "198.51.100.7" and rules == [("open_port", status.port)]
    kind, path, who, said = public.asked[0]
    assert (kind, path) == ("PUT", "/v1/servers") and said["port"] == status.port
    assert one._plan.identity.token in who and one._plan.identity.key not in json.dumps(said)
    assert not one._allowed(ipaddress.IPv4Address("198.51.100.7").packed, 6, 80)
    assert one.stop(wait=10) and one.status.state == host.OFF and not one.status.problem
    assert public.kinds == ["PUT", "DELETE"] and rules[-1] == ("close_port", 0)


def test_a_host_that_cannot_be_reached_says_why_and_tries_again(public, tmp_path, monkeypatch):
    class Way:
        opened = closed = 0

        def open(self, port, name):
            self.opened += 1

        def close(self, port):
            self.closed += 1

        def is_last(self):
            return False

    way = Way()
    monkeypatch.setattr(router, "find", lambda here: way)
    monkeypatch.setattr(host, "local_address", lambda: "192.168.1.5")
    public.answers = [(422, {"error": "unreachable"}), (200, {"ip": "198.51.100.7"})]
    one = host.Host(plan(tmp_path))
    one.start()
    wait_for(one, host.HIDDEN)
    assert one.status.problem == directory.SHARED
    one.try_again()
    wait_for(one, host.LISTED)
    assert not one.status.problem and way.opened == 2
    assert one.stop(wait=10) and way.closed == 1


def test_a_port_that_the_router_needs_elsewhere(public, tmp_path, monkeypatch):
    class Way:
        def open(self, port, name):
            raise router.RouterError(router.OCCUPIED)

    monkeypatch.setattr(router, "find", lambda here: Way())
    monkeypatch.setattr(host, "local_address", lambda: "192.168.1.5")
    public.answers = [(422, {"error": "unreachable"})]
    one = host.Host(plan(tmp_path))
    one.start()
    wait_for(one, host.HIDDEN)
    assert one.status.problem == host.PORT_ELSEWHERE
    assert one.stop(wait=10)


@pytest.mark.parametrize(
    "answer, problem",
    [
        ((409, {"error": "taken"}), directory.TAKEN),
        ((403, {"error": "blocked"}), directory.BLOCKED),
        ((400, {"error": "ipv4"}), directory.NO_IPV4),
    ],
)
def test_a_host_that_is_refused_ends(public, tmp_path, answer, problem):
    public.answers = [answer]
    one = host.Host(plan(tmp_path))
    one.start()
    wait_for(one, host.OFF)
    assert one.status.problem == problem


@pytest.mark.parametrize(
    "answer", [(503, {"error": "busy"}), (200, b"<html>"), (200, {}), (200, []), (500, b"")]
)
def test_a_list_in_trouble_does_not_end_hosting(public, tmp_path, answer):
    public.answers = [answer]
    one = host.Host(plan(tmp_path))
    one.start()
    wait_for(one, host.HIDDEN)
    assert one.status.problem == directory.NO_ANSWER
    assert one.stop(wait=10)


def test_a_port_in_use_is_told(public, tmp_path):
    first = host.Host(plan(tmp_path))
    first.start()
    wait_for(first, host.LISTED)
    second = host.Host(plan(tmp_path, port=first.status.port))
    second.start()
    wait_for(second, host.OFF)
    assert second.status.problem == host.PORT_USED and first.status.state == host.LISTED
    assert first.stop(wait=10)


def test_the_diary_forgets_after_a_while(tmp_path):
    path = tmp_path / "guests.log"
    path.write_text("2020-01-01 00:00:00 UTC  192.0.2.1:5 came\n", "utf-8")
    host.Diary(path).note("192.0.2.2:5 came")
    (line,) = path.read_text("utf-8").splitlines()
    assert line.endswith("UTC  192.0.2.2:5 came")


# -- the router and the firewall ----------------------------------------------

DEVICE = """<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><device><serviceList>
<service><serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType>
<controlURL>{control}</controlURL></service></serviceList></device></root>"""


def test_the_router_is_asked_only_where_it_says_it_is(monkeypatch):
    asked = []

    def get(url, headers=None, data=None, **_):
        asked.append((url, headers, data))
        if data is None:
            return web.Page(200, url, DEVICE.format(control=control).encode())
        if b"<NewLeaseDuration>7200" in data:
            return web.Page(500, url, b"<errorCode>725</errorCode>")
        return web.Page(200, url, b"<NewExternalIPAddress>100.64.3.4</NewExternalIPAddress>")

    monkeypatch.setattr(web, "get", get)
    control = "/control"
    way = router._read("http://192.168.1.1:5000/desc.xml", "192.168.1.5")
    way.open(51000, "A <name>")
    assert asked[1][0] == "http://192.168.1.1:5000/control"
    assert b"A &lt;name&gt;" in asked[1][2] and b"<NewInternalClient>192.168.1.5<" in asked[1][2]
    assert len(asked) == 5  # Both kinds, first for a while and then for ever.
    assert not way.is_last()  # The provider's shared kind of address.
    asked.clear()

    def occupied(url, headers=None, data=None, **_):
        asked.append(data)
        taken = b"AddPortMapping" in data and b"<NewProtocol>TCP<" in data
        return web.Page(500 if taken else 200, url, b"<errorCode>718</errorCode>")

    with monkeypatch.context() as patched:
        patched.setattr(web, "get", occupied)
        with pytest.raises(router.RouterError, match=router.OCCUPIED):
            way.open(51000, "A")
    assert b"DeletePortMapping" in asked[-1] and b"<NewProtocol>UDP<" in asked[-1]
    assert len(asked) == 3  # What another device has is left alone.
    control = "http://203.0.113.9/elsewhere"
    assert router._read("http://192.168.1.1:5000/desc.xml", "192.168.1.5") is None


def test_the_firewall_is_opened_for_one_port_and_closed_again(monkeypatch):
    calls = []
    monkeypatch.setattr(inbound.system, "WINDOWS", True)
    monkeypatch.setattr(
        inbound,
        "_netsh",
        lambda *words: (
            calls.append(words) or type("Done", (), {"returncode": 0, "stdout": "", "stderr": ""})()
        ),
    )
    tasks = helper.Tasks(lambda event: None)
    for wrong in (0, 70000, "80", "80 remoteip=any", None, True):
        assert "error" in helper.answer(tasks, {"id": 1, "task": "open_port", "values": {"port": wrong}})
    assert not calls
    assert "result" in helper.answer(tasks, {"id": 1, "task": "open_port", "values": {"port": 51000}})
    added = [words for words in calls if words[0] == "add"]
    assert len(added) == 2 and all("localport=51000" in words and "dir=in" in words for words in added)
    calls.clear()
    tasks.close()  # As when the app is gone.
    assert calls == [("delete", "rule", f"name={inbound.RULE}")]


# -- the host view ------------------------------------------------------------


def press(button):
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


@pytest.fixture
def hosting_win(win, public, monkeypatch):
    win.set_view("host")
    yield win
    if win.host:
        win.host.stop(wait=10)
        win.host = None


def test_hosting_needs_agreement(hosting_win):
    win, page = hosting_win, hosting_win.host_page
    assert win.pages.currentIndex() == 2 and win.size() == win.maximumSize()
    assert not page.agree.isChecked() and not page.button.isEnabled()
    win.start_hosting()  # Not even another way.
    assert not win.host
    press(page.agree)
    assert win.storage.settings.host_accepted and page.button.isEnabled()
    page.boxes["host_guests"].setValue(2)
    press(page.button)
    until(lambda: win.host_status().state == host.LISTED)
    until(lambda: "198.51.100.7" in page.detail.text())  # The host's thread is ahead of the window.
    assert page.button.text() == "Stop hosting" and not page.choices.isVisible()
    assert win.host._plan.most == 2 and win.view_switch._marked == {2}
    saved = win.storage.load_host()
    assert saved["key"] == win.host._plan.identity.key
    assert saved["key"] not in (win.storage.folder / "host.json").read_text() or os.name != "nt"
    port = win.storage.settings.host_port
    press(page.button)
    until(lambda: not win.host)
    until(lambda: page.button.text() == "Start hosting")
    assert not win.view_switch._marked
    press(page.button)  # The same server as before.
    until(lambda: win.host_status().state == host.LISTED)
    assert win.host._plan.port == port and win.host._plan.identity.key == saved["key"]


def test_the_host_chooses_the_port(hosting_win):
    win, page = hosting_win, hosting_win.host_page
    box, settings = page.boxes["host_port"], win.storage.settings
    assert box.text() == "Automatic"
    press(page.agree)
    used = host.choose_port()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as other:
        other.bind((host.EVERYWHERE, used))
        other.listen()
        box.lineEdit().selectAll()
        QTest.keyClicks(box, str(used))
        assert not settings.host_port  # Not while it is being typed.
        press(page.button)
        assert settings.host_port == used and not win.host
        assert "Another program" in page.detail.text() and page.choices.isVisible()
        box.setValue(25)
        assert "mail" in page.detail.text()
        box.setValue(used)
        assert "Another program" in page.detail.text()
    press(page.button)  # That program has ended.
    until(lambda: win.host_status().state == host.LISTED)
    assert win.host._plan.port == used and not win.last_host.problem
    press(page.button)
    until(lambda: not win.host)
    box.setValue(0)
    press(page.button)
    until(lambda: win.host_status().state == host.LISTED)
    assert settings.host_port and box.value() == settings.host_port  # The one that was chosen.


def test_why_a_port_cannot_be_used(monkeypatch):
    def refused(number):
        class Socket(socket.socket):
            def bind(self, place):
                raise OSError(number, "no")

        monkeypatch.setattr(host.socket, "socket", Socket)
        return host.port_problem(45671)

    assert refused(errno.EACCES) == host.PORT_REFUSED
    assert refused(errno.EADDRINUSE) == host.PORT_USED


def test_connecting_ends_hosting_and_prevents_it(hosting_win):
    win, page = hosting_win, hosting_win.host_page
    press(page.agree)
    press(page.button)
    until(lambda: win.host_status().state == host.LISTED)
    process = connect(win)
    until(lambda: not win.host)
    process.on_state(engine.CONNECTED, "")
    until(lambda: win.state == engine.CONNECTED)
    assert win.last_host.problem == hosting.ENDED
    assert not page.button.isEnabled() and "Disconnect" in page.detail.text()


def test_the_kill_switch_prevents_hosting(hosting_win, monkeypatch):
    win = hosting_win
    win.storage.settings.host_accepted = True
    win.blocking = True
    win.start_hosting()
    assert not win.host and win.why_not_host() == hosting.UNBLOCK_FIRST
    win.blocking = False


def test_closing_the_window_goes_on_and_says_so(hosting_win, monkeypatch):
    win, said = hosting_win, []
    win.storage.settings.host_accepted = win.storage.settings.tray_explained = True
    win.start_hosting()
    until(lambda: win.host_status().state == host.LISTED)
    monkeypatch.setattr(type(win.tray), "usable", True)
    monkeypatch.setattr(win.tray, "say", lambda title, text: said.append(title))
    win.close()
    assert win.host and not win.isVisible() and said == ["You are hosting a server"]
    ours = win.host
    win.quit()
    until(lambda: not ours._thread.is_alive())


def test_without_a_list_the_view_says_so(win, monkeypatch):
    monkeypatch.delenv("YABAI_LIST", raising=False)
    monkeypatch.setattr(directory, "LIST_URL", "")
    win.set_view("host")
    win.storage.settings.host_accepted = True
    win.start_hosting()
    assert not win.host and "does not exist yet" in win.host_page.detail.text()


# -- the window's size --------------------------------------------------------


def test_the_window_grows_and_shrinks_smoothly(win, monkeypatch):
    monkeypatch.setattr(motion, "RESIZING", 200)
    monkeypatch.setattr(motion.globe, "_still", lambda: False)
    small = win.size()
    win.set_view("advanced")
    assert win.size() == small and win.pages.isHidden()  # A picture, so nothing jumps.
    seen = []
    until(lambda: seen.append(win.width()) or not win._resizing)
    assert seen == sorted(seen) and len(set(seen)) > 3
    wide = win.size()
    assert wide.width() > small.width() and win.pages.isVisible() and win.maximumWidth() > 5000
    win.set_view("host")
    until(lambda: win.width() < wide.width())
    assert small.width() < win.width() < wide.width()
    win.set_view("advanced")  # Changed their mind on the way.
    until(lambda: not win._resizing)
    assert win.size() == wide
    win.set_view("simple")
    until(lambda: not win._resizing)
    assert win.size() == small == win.maximumSize()
    place = win.pos()
    for view in ("advanced", "simple"):
        win.set_view(view)
        until(lambda: not win._resizing)
    assert win.pos() == place  # It does not wander about.
    win.set_view("host")  # The same size: it only fades.
    assert win._resizing
    until(lambda: not win._resizing)
    assert win.pages.isVisible() and (win.size(), win.pos()) == (small, place)


def test_the_corner_stays_while_the_size_changes(win, monkeypatch):
    """Windows shows a moved window before it is drawn again: everything in it would tremble."""
    monkeypatch.setattr(motion, "RESIZING", 200)
    monkeypatch.setattr(motion.globe, "_still", lambda: False)
    room = win.screen().availableGeometry()
    monkeypatch.setattr(win, "_wide", win.minimumSize() + QSize(60, 0))
    for start in (room.topLeft() + QPoint(5, 40), room.topRight() - QPoint(win.width(), -40)):
        win.move(start)
        for view in ("advanced", "simple"):
            seen = []
            win.set_view(view)
            until(lambda: seen.append(win.geometry()) or not win._resizing)
            for one, two in zip(seen, seen[1:]):
                assert one.topLeft() == two.topLeft() or one.size() == two.size()
