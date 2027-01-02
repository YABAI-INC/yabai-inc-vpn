# For developers

Needs Python 3.11 or newer. One test also uses OpenVPN, if it is installed. `OPENVPN_BIN` and
`WIREGUARD_BIN` choose other programs while developing; the built app ignores them, because it
runs those programs as administrator.

```
python -m venv .venv
.venv\Scripts\activate        # Linux and Mac: source .venv/bin/activate
pip install -e ".[dev]"
python -m immersionvpn
python -m pytest
```

Ruff finds likely mistakes and keeps the layout: `python -m ruff check --fix .` and `python -m ruff format .`
`python tools/quality.py` tells whether functions or files got more complex or longer than they may be, and
`python -m pytest tests/screens.py` makes pictures of every view in `build/screens`. GitHub runs the first three
for every change. [DESIGN.md](../DESIGN.md) says how the window should look, and [CLAUDE.md](../CLAUDE.md) what
Claude Code has to know; its hooks are in `.claude/`.

| To build for | Run |
| --- | --- |
| Windows | `pyinstaller --noconfirm packaging/immersionvpn.spec`, then `iscc packaging\installer.iss` ([Inno Setup](https://jrsoftware.org/isinfo.php)) |
| Linux | `pyinstaller --noconfirm packaging/immersionvpn.spec`, then `python packaging/linux.py`. Build on the oldest system it should run on |
| Mac | `packaging/mac.sh openvpn` once, then `packaging/mac.sh app` |
| Nix | `nix build`. The package is `packaging/package.nix`, and `packaging/module.nix` sets up NixOS. `nix develop` opens a shell with everything for working on the code |

GitHub builds all of them for every change, and publishes the first three for a tag such as `v1.0.0`.

The program is in `immersionvpn/`, in six folders. None of the first four knows about the window.

| `core/` | What everything else builds on |
| --- | --- |
| `storage.py`, `system.py`, `web.py` | Saved data, administrator rights, web requests |
| `browser.py` | Opening a browser window of its own, for Tor and for signing in |
| `i18n.py`, `countries.py` | Translations and country names, from one file per language in `languages/` |
| `languages.py` | Further languages the user adds. They are in [languages/](../languages/) at the top of the repository |
| `backup.py` | Settings in a file or a shared folder |
| `updates.py`, `problems.py` | Finding a newer version; reports of unexpected errors |
| `background.py` | Work that must not hold up the window |

| `finding/` | Finding a good server |
| --- | --- |
| `servers.py`, `sources.py` | The list; VPN Gate's mirrors, VPNBook, Riseup and imported profiles |
| `tester.py`, `netcheck.py` | Test servers and rank them |
| `services.py`, `netflix.py` | What to ask each streaming service, and how to read its answer |
| `signin.py`, `confirmed.py` | Signing in to Netflix; what its members saw through which server |
| `filters.py` | Which servers the advanced view shows |

| `vpn/` | Connecting |
| --- | --- |
| `config.py` | Rebuilds each profile from checked values only |
| `engine.py`, `programs.py` | Run OpenVPN; install and update the programs that connect |
| `wireguard.py` | WireGuard, for tests and for real connections |
| `tunnel.py`, `traffic.py` | The small OpenVPN client used for testing, and the web pages it loads |
| `tor.py` | The browser window that goes through Tor |
| `helper.py`, `rights.py` | The part with administrator rights, and how the app asks it for something |
| `killswitch.py`, `layers.py` | The firewall rule that blocks the internet outside the VPN, also while chosen apps go around it |
| `cutting.py` | Ends connections from before the VPN, which would otherwise stay outside it |
| `splittunnel.py` | Choosing which apps use the VPN |
| `inbound.py` | Letting guests of a hosted server through Windows' firewall |
| `routes.py`, `unix.py` | Removing what a crashed OpenVPN left on Windows; how Linux and Mac do all this |

| `hosting/` | Being a server for others |
| --- | --- |
| `host.py` | Starts everything in the right order, and tidies up |
| `guests.py`, `relay.py` | A WireGuard server inside the app; what guests send to the internet, and where they may not go |
| `directory.py` | The public list. Its other end, a small server, is not in this repository |
| `router.py` | Asking the home router to open a port |

| `ui/` | The window |
| --- | --- |
| `window.py` with `choosing.py`, `connecting.py`, `hosting.py`, `updating.py` | Decides what happens when |
| `simple.py`, `globe.py`, `motion.py` | The simple view, its globe and how it moves |
| `hostpage.py` | The host view |
| `advanced.py`, `table.py`, `columns.py` | The advanced view, its table, and what each column says |
| `settings.py`, `dialogs.py`, `widgets.py`, `theme.py` | The settings, small dialogs, shared parts, colours and fonts |
| `tray.py` | The icon beside the clock, and starting with the computer |

| `cli/` | The command `yabaivpn` |
| --- | --- |
| `terminal.py` | What runs in the terminal, and asks the app |
| `commands.py`, `line.py`, `words.py` | What the app does for it: all commands, the line to the terminal, and shared text |
| `connection.py`, `listed.py`, `offers.py`, `sharing.py`, `program.py` | The commands themselves, by subject |

[FEATURES.md](FEATURES.md) lists every feature and where it exists, and
[PLATFORMS.md](PLATFORMS.md) says how each system is supported and what is planned. A feature is added to that list
in the same change; a test checks it.

`tools/check_services.py` asks every streaming service from where it runs, and GitHub does that every
Monday, because the services change their websites without notice.
`tools/check_connecting.py` makes a real connection on Linux or Mac, and tries the kill switch.
`tools/check_mac.sh` does the same with the built Mac app, on GitHub only. `tools/make_art.py` makes the icon and the globe's map. `tools/winget.py <version>` writes the
files for [winget](https://github.com/microsoft/winget-pkgs) from a published release.
