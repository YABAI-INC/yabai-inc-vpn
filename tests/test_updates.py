import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from immersionvpn.core import updates

OWN = "https://github.com/YABAI-INC/yabai-inc-vpn/releases/download/v9.0.0/"
DATA = b"the new version"


def release(tag, page="https://github.com/YABAI-INC/yabai-inc-vpn/releases/tag/v9.0.0", assets=()):
    return json.dumps({"tag_name": tag, "html_url": page, "body": "Notes", "assets": list(assets)}).encode()


def asset(name, url=None, data=DATA, digest=True):
    return {
        "name": name,
        "browser_download_url": url or OWN + name,
        "size": len(data),
        "digest": "sha256:" + hashlib.sha256(data).hexdigest() if digest else None,
    }


def test_only_a_newer_version_is_offered():
    found = updates.newer(release("v0.9.0"), "0.8.0")
    assert (found.version, found.page, found.notes) == (
        "0.9.0",
        "https://github.com/YABAI-INC/yabai-inc-vpn/releases/tag/v9.0.0",
        "Notes",
    )
    assert updates.newer(release("v0.10"), "0.9.3").version == "0.10.0"
    assert updates.newer(release("v0.8.0"), "0.8.0") is None
    assert updates.newer(release("0.7.9"), "0.8.0") is None


def test_odd_answers_are_ignored():
    assert updates.newer(release("v1.0.0-beta"), "0.8.0") is None
    assert updates.newer(release("v9.0.0", "https://evil.example/download.exe"), "0.8.0") is None
    assert updates.newer(release("v9.0.0", "https://github.com.evil.example/a/b/releases/"), "0.8.0") is None
    assert updates.newer(b"not json", "0.8.0") is None
    assert updates.newer(b'{"message": "Not Found"}', "0.8.0") is None
    assert updates.newer(b"[]", "0.8.0") is None


def test_only_own_files_with_a_checksum_can_be_installed(monkeypatch):
    monkeypatch.setattr(updates.system, "WINDOWS", True)
    found = updates.newer(
        release(
            "v9.0.0",
            assets=[
                asset("YABAI-NET-VPN-9.0.0-windows-setup.exe"),
                asset("YABAI-NET-VPN-9.0.0-windows-portable.exe"),
                asset("Other.exe", url="https://evil.example/Other.exe"),
                asset(
                    "Another.exe", url="https://github.com/someone-else/x/releases/download/v9/Another.exe"
                ),
                asset("NoSum.exe", digest=False),
            ],
        ),
        "0.9.0",
    )
    assert [a.name for a in found.assets] == [
        "YABAI-NET-VPN-9.0.0-windows-setup.exe",
        "YABAI-NET-VPN-9.0.0-windows-portable.exe",
    ]
    assert found.file_for(portable=False).name == "YABAI-NET-VPN-9.0.0-windows-setup.exe"
    assert found.file_for(portable=True).name == "YABAI-NET-VPN-9.0.0-windows-portable.exe"
    assert updates.newer(release("v9.0.0"), "0.9.0").file_for(False) is None


def test_no_answer_means_no_offer(monkeypatch):
    def fail(*args, **kwargs):
        raise updates.web.WebError("offline")

    monkeypatch.setattr(updates.web, "get", fail)
    assert updates.check() is None
    item = updates.Asset("x.exe", OWN + "x.exe", hashlib.sha256(DATA).hexdigest(), len(DATA))
    with pytest.raises(updates.UpdateError):
        updates.download(item)


def test_a_download_must_match_its_checksum(monkeypatch):
    seen = []

    def get(url, timeout, enough, limit):
        enough(bytearray(DATA))
        return updates.web.Page(200, url, body)

    monkeypatch.setattr(updates.web, "get", get)
    item = updates.Asset("x.exe", OWN + "x.exe", hashlib.sha256(DATA).hexdigest(), len(DATA))
    body = DATA
    assert updates.download(item, seen.append) == DATA and seen == [len(DATA)]
    body = DATA + b" and something else"
    with pytest.raises(updates.UpdateError):
        updates.download(item)


def test_the_portable_version_for_linux_is_packed(tmp_path, monkeypatch):
    monkeypatch.setattr(updates.system, "WINDOWS", False)
    monkeypatch.setattr(updates.system, "MAC", False)
    monkeypatch.setattr(updates.system, "machine", lambda: "amd64")
    program = tmp_path / "YABAI-NET-VPN-Portable"
    program.write_bytes(b"old version")
    monkeypatch.setattr(sys, "executable", str(program))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    name = "YABAI-NET-VPN-9.0.0-linux-amd64-portable.tar.gz"
    found = updates.newer(
        release("v9.0.0", assets=[asset("YABAI-NET-VPN-9.0.0-windows-portable.exe"), asset(name)]), "0.9.0"
    )
    assert updates.can_install() and found.file_for(portable=True).name == name
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as bundle:
        item = tarfile.TarInfo("YABAI-NET-VPN-Portable")
        item.size = len(DATA)
        bundle.addfile(item, io.BytesIO(DATA))
    assert updates.replace_portable(packed.getvalue()).read_bytes() == DATA
    if os.name != "nt":
        assert os.access(program, os.X_OK)
    with pytest.raises(updates.UpdateError):
        updates.replace_portable(b"not packed")
    assert program.read_bytes() == DATA


def test_an_update_is_found_under_another_name(monkeypatch):
    """By the end of its name; under the present one first, if it is there twice."""
    monkeypatch.setattr(updates.system, "WINDOWS", True)
    other, own = (f"YABAI-{n}-VPN-9.0.0-windows-setup.exe" for n in ("INC", "NET"))
    for names, wanted in (([other], other), ([other, own], own)):
        found = updates.newer(release("v9.0.0", assets=[asset(name) for name in names]), "0.9.0")
        assert found.file_for(portable=False).name == wanted
        assert found.file_for(portable=True) is None


def test_the_portable_version_replaces_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(updates.system, "WINDOWS", True)
    program = tmp_path / "YABAI-NET-VPN-Portable.exe"
    program.write_bytes(b"old version")
    monkeypatch.setattr(sys, "executable", str(program))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert updates.is_portable()
    assert updates.replace_portable(DATA) == program
    assert program.read_bytes() == DATA
    old = tmp_path / "YABAI-NET-VPN-Portable.old.exe"
    assert old.read_bytes() == b"old version"
    updates.remove_old_portable()  # At the next start.
    assert sorted(p.name for p in tmp_path.iterdir()) == ["YABAI-NET-VPN-Portable.exe"]


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_the_installer_cannot_be_swapped_before_it_starts(tmp_path):
    path = tmp_path / "setup.exe"
    handle = updates._locked_file(path, DATA)
    try:
        with pytest.raises(PermissionError):
            open(path, "r+b")
        with pytest.raises(PermissionError):
            path.rename(tmp_path / "moved.exe")
        assert path.read_bytes() == DATA  # Windows itself may still read it.
    finally:
        updates._close(handle)
    path.unlink()


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_windows_starts_the_installer_while_it_is_locked(tmp_path):
    path = tmp_path / "setup.exe"
    program = Path(os.environ["SystemRoot"], "System32", "whoami.exe").read_bytes()
    handle = updates._locked_file(path, program)
    try:
        assert subprocess.run([str(path)], capture_output=True).returncode == 0
    finally:
        updates._close(handle)


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_an_installer_changed_before_it_is_locked_is_not_started(tmp_path, monkeypatch):
    path = tmp_path / "setup.exe"
    monkeypatch.setattr(Path, "write_bytes", lambda self, data: open(self, "wb").write(b"other"))
    with pytest.raises(OSError):
        updates._locked_file(path, DATA)
    path.unlink()  # Not locked any more.
