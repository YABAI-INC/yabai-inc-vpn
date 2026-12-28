# YABAI-INC VPN

A desktop VPN client in Python and PyQt6, one program for Windows, Linux and Mac. Users trust it with their
safety: a leak or a kill switch that fails silently is worse than a crash.

Read before you change something there: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) says what each file is for,
[docs/FEATURES.md](docs/FEATURES.md) lists every feature, [DESIGN.md](DESIGN.md) is for anything in `ui/`.

## Commands

Use the Python in `.venv` (`.venv\Scripts\python.exe`, elsewhere `.venv/bin/python`).

| | |
| --- | --- |
| Tests while working | `python -m pytest tests/test_window.py -k name` |
| All tests, under a minute | `python -m pytest -n 4` |
| Mistakes and layout | `python -m ruff check --fix .` and `python -m ruff format .` |
| Is it worse than before? | `python tools/quality.py` |
| Pictures of every view, in `build/screens` | `python -m pytest tests/screens.py` |

Hooks run Ruff and `quality.py` by themselves. The tests and pictures are up to you.

## How to work

- For a bug, first write a test that fails because of it. Then fix the cause, for everything that has it.
- Make the smallest change that solves the whole task. Look for an existing function or widget first.
- Say something works only after you ran it, and say what you could not try, such as another system.
- After changing `ui/`, make the pictures and look at them.
- Commit and push only when asked. A tag `v*` publishes a release to all users: never make one unasked.

## Rules of this project

- `core/`, `finding/`, `vpn/` and `hosting/` know nothing of `ui/` or `cli/`. A test checks it.
- `vpn/helper.py` runs as administrator. Whatever reaches it is untrusted: accept only checked values, as
  `Tasks` and `vpn/config.py` do. Never pass a server's profile on as it came.
- Work that takes time goes through `core/background.py`, never in the window's thread.
- What differs between systems belongs in `vpn/unix.py` or behind `system.WINDOWS`, `system.MAC`.
- No test may use the internet, change this computer or make a real connection. `tests/desk.py` has a window
  with nothing real behind it.
- Every text the user sees goes through `tr("…")` and into all files of `immersionvpn/languages/`.
- A new setting, feature or file is added to `docs/FEATURES.md` in the same change; a new file also to
  `docs/DEVELOPMENT.md`.
- `old_version/` is only kept as history. Leave it alone.
- Comments say why, in plain English, in the style of those around them.

## Limits that only a person may loosen

`tools/quality.json` has what is already too complex or too long. It may shrink, but not grow. If a check
stops you, solve the cause. Do not raise a number there, add `noqa`, skip a test or weaken an assertion to get
past it; if you think it is right to, ask first and say why.

## Learned from mistakes

Add a line here when something went wrong that a check cannot catch. Remove lines that are no longer true.

- On Windows, closing an asyncio UDP socket drops what still waits to be sent. See `Tunnel.close`.
