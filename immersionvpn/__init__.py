"""YABAI-NET VPN: a simple desktop client for the free VPN Gate servers."""

__version__ = "1.2.1"
APP_NAME = "YABAI-NET VPN"
FILE_NAME = "YABAI-NET-VPN"  # The same for files, as GitHub changes spaces in their names.
# What the files were called up to version 1.2. Those versions look for updates by this name, so
# each release has its files under it as well. See .github/workflows/build.yml.
FORMER_FILE_NAME = "YABAI-INC-VPN"
REPOSITORY = "https://github.com/YABAI-INC/yabai-inc-vpn"
# The list of servers that users host, set up as cloudflare/README.md describes. Without
# one, the app offers neither hosting nor those servers.
LIST_URL = "https://api.yabailist.workers.dev"


def release_file(kind: str, version: str = __version__) -> str:
    """What a file of a release is called. ``kind`` is such as "windows-setup.exe"."""
    return f"{FILE_NAME}-{version}-{kind}"
