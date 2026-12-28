"""Make the package and the portable version for Linux from what PyInstaller has built.

    pyinstaller --noconfirm packaging/immersionvpn.spec
    python packaging/linux.py

Build on the oldest system that should be supported: the app runs on that and on newer ones.
"""

import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from immersionvpn import APP_NAME, FILE_NAME, FORMER_FILE_NAME, __version__, release_file

DIST, BUILD = ROOT / "dist", ROOT / "build" / "deb"
KIND = subprocess.run(
    ["dpkg", "--print-architecture"], capture_output=True, text=True, check=True
).stdout.strip()  # "amd64" or "arm64", as in system.machine().

CONTROL = f"""\
Package: immersion-vpn
Version: {__version__}
Architecture: {KIND}
Maintainer: {APP_NAME} <noreply@github.com>
Section: net
Priority: optional
Homepage: https://github.com/YABAI-INC/yabai-inc-vpn
Depends: openvpn, nftables, iproute2, pkexec | policykit-1, libegl1, libgl1, libfontconfig1, \
libdbus-1-3, libxkbcommon-x11-0, libxcb-cursor0, libxcb-icccm4, libxcb-keysyms1, libxcb-shape0
Recommends: wireguard-tools
Description: Free VPN servers that work with streaming services
 Tests volunteer-run VPN Gate servers and connects to the one that works best with
 the streaming services you choose.
"""

# The kill switch must not outlive the app. An update only replaces the files.
BEFORE_REMOVAL = """\
#!/bin/sh
if [ "$1" = remove ]; then /opt/immersion-vpn/ImmersionVPN --remove-service || true; fi
"""

# Without a command it explains them, instead of opening the window.
TERMINAL = """\
#!/bin/sh
[ $# = 0 ] && set -- --help
exec /opt/immersion-vpn/ImmersionVPN "$@"
"""

DESKTOP = f"""\
[Desktop Entry]
Type=Application
Name={APP_NAME}
Comment=Free VPN servers that work with streaming services
Exec=/opt/immersion-vpn/ImmersionVPN
Icon=immersionvpn
Categories=Network;
Keywords=vpn;streaming;
"""

# Whoever sits at this computer may connect without a password, as with a Wi-Fi network.
# Only this app, which only root can change, and only its helper; see helper.py.
POLICY = f"""\
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE policyconfig PUBLIC "-//freedesktop//DTD PolicyKit Policy Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/PolicyKit/1/policyconfig.dtd">
<policyconfig>
  <action id="com.immersionvpn.helper">
    <description>Connect with {APP_NAME}</description>
    <message>{APP_NAME} needs your password to connect.</message>
    <defaults>
      <allow_any>auth_admin</allow_any>
      <allow_inactive>auth_admin</allow_inactive>
      <allow_active>yes</allow_active>
    </defaults>
    <annotate key="org.freedesktop.policykit.exec.path">/opt/immersion-vpn/ImmersionVPN</annotate>
    <annotate key="org.freedesktop.policykit.exec.argv1">--helper</annotate>
  </action>
</policyconfig>
"""


def main() -> None:
    shutil.rmtree(BUILD, ignore_errors=True)
    shutil.copytree(DIST / "ImmersionVPN", BUILD / "opt/immersion-vpn", symlinks=True)
    for name, text, mode in (
        ("DEBIAN/control", CONTROL, 0o644),
        ("DEBIAN/prerm", BEFORE_REMOVAL, 0o755),
        ("usr/bin/yabaivpn", TERMINAL, 0o755),
        ("usr/share/applications/immersionvpn.desktop", DESKTOP, 0o644),
        ("usr/share/polkit-1/actions/com.immersionvpn.helper.policy", POLICY, 0o644),
        ("usr/share/doc/immersion-vpn/copyright", (ROOT / "LICENSE").read_text(), 0o644),
    ):
        path = BUILD / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(mode)
    icon = BUILD / "usr/share/icons/hicolor/256x256/apps/immersionvpn.png"
    icon.parent.mkdir(parents=True)
    shutil.copy(ROOT / "immersionvpn/assets/immersionvpn.png", icon)
    (BUILD / "usr/bin/immersion-vpn").symlink_to("/opt/immersion-vpn/ImmersionVPN")
    for path in BUILD.rglob("*"):  # Nobody but root may change what runs as root.
        if not path.is_symlink():
            path.chmod(path.stat().st_mode & ~0o022 | 0o444 | (0o111 if path.is_dir() else 0))
    subprocess.run(
        [
            "dpkg-deb",
            "--build",
            "--root-owner-group",
            str(BUILD),
            str(DIST / release_file(f"linux-{KIND}.deb")),
        ],
        check=True,
    )
    # Packed, because a downloaded file is not allowed to run and this one keeps that right.
    name = f"{FILE_NAME}-Portable"
    with tarfile.open(DIST / release_file(f"linux-{KIND}-portable.tar.gz"), "w:gz") as pack:
        pack.add(DIST / name, name)
    # The same for the updates of versions up to 1.2, which expect the former name inside too.
    former = DIST / release_file(f"linux-{KIND}-portable.tar.gz").replace(FILE_NAME, FORMER_FILE_NAME)
    with tarfile.open(former, "w:gz") as pack:
        pack.add(DIST / name, f"{FORMER_FILE_NAME}-Portable")


if __name__ == "__main__":
    main()
