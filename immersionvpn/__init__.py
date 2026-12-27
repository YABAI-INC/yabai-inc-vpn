"""YABAI INC. VPN: a simple desktop client for the free VPN Gate servers."""

__version__ = "1.0.0"
APP_NAME = "YABAI INC. VPN"
FILE_NAME = "YABAI-INC-VPN"  # The same for files, as GitHub changes spaces in their names.
REPOSITORY = "https://github.com/YABAI-INC/yabainet-vpn"
# The list of servers that users host, set up as cloudflare/README.md describes. Without
# one, the app offers neither hosting nor those servers.
LIST_URL = "https://api.yabailist.workers.dev"


def release_file(kind: str, version: str = __version__) -> str:
    """What a file of a release is called. ``kind`` is such as "windows-setup.exe"."""
    return f"{FILE_NAME}-{version}-{kind}"
