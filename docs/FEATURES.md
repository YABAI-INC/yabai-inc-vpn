# Features

The one list of everything the app can do, on every system. Windows, Linux and Mac are one program;
the others are only planned. [PLATFORMS.md](PLATFORMS.md) says how each is built.

**The rule:** a change that adds, changes or removes a feature also changes this list. On the systems
where it does not exist yet, it is marked *Planned* or *No* in the same change, so nothing is
forgotten and nobody has to compare apps by hand. `tests/test_docs.py` fails if a setting or a file of the
program is missing here, or if this list names one that no longer exists.

| Mark | Meaning |
| --- | --- |
| Yes | It is there |
| Planned | It belongs in that version's first release |
| Later | Wanted, but not for the first release |
| System | The system does this itself; the app only points to it |
| No | Left out on purpose |

Android gets the simple screen and little else. iPhone has no app; its column says what the *Use on
your phone* panel proposed in PLATFORMS.md would cover.

## The simple screen

| Feature | Settings | Windows | Mac | Linux | Android | iPhone |
| --- | --- | --- | --- | --- | --- | --- |
| Choose a country, get its three best servers | `country` | Yes | Yes | Yes | Planned | Planned |
| "Choose for me": connect to the best by itself | | Yes | Yes | Yes | Planned | No |
| Judge servers only by the ticked services | `services` | Yes | Yes | Yes | Planned | Planned |
| Open with no country chosen, so that nothing is tested unasked | | Yes | Yes | Yes | Yes | No |
| Test as soon as a country is chosen | `test_on_start` | Yes | Yes | Yes | Planned | No |
| Connect again to the last server | `last_server` | Yes | Yes | Yes | Planned | No |
| Favourites | `favourites` | Yes | Yes | Yes | Planned | No |
| Connect when the app starts | `connect_at_start` | Yes | Yes | Yes | Later | No |
| A globe that turns to the country and shows how the connection is going | | Yes | Yes | Yes | Later | No |
| Explain once who runs the servers | `notice_accepted` | Yes | Yes | Yes | Planned | Planned |

## While connected

| Feature | Settings | Windows | Mac | Linux | Android | iPhone |
| --- | --- | --- | --- | --- | --- | --- |
| Show the address and country that websites see | | Yes | Yes | Yes | Planned | No |
| Check the streaming services over the real connection | `check_after_connect` | Yes | Yes | Yes | Planned | No |
| Buttons that open the streaming services | | Yes | Yes | Yes | Planned | No |
| Time connected and data used | | Yes | Yes | Yes | Planned | No |
| Go on to the next best server when one is lost | `reconnect`, `fallback_attempts` | Yes | Yes | Yes | Planned | No |
| Give up on a server after a while | `connect_seconds` | Yes | Yes | Yes | Planned | No |
| Prevent leaks through IPv6 and name lookups | `leak_protection`, `dns` | Yes | Yes | Yes | Planned | No |
| Kill switch | `kill_switch` | Yes | Yes | Yes | System | No |
| Choose which apps use the VPN | `split_mode`, `split_apps` | Yes | No | Later | Later | No |
| Icon beside the clock; closing the window minimizes to it, only while connected, or quits | `on_close`, `tray_explained` | Yes | Yes | Yes | System | No |
| Start together with the computer | `start_with_system` | Yes | Yes | Yes | System | No |

## Testing servers

| Feature | Settings | Windows | Mac | Linux | Android | iPhone |
| --- | --- | --- | --- | --- | --- | --- |
| Log in to every server and time it, without redirecting traffic | `parallel_tests`, `test_seconds` | Yes | Yes | Yes | Planned | Planned |
| Real download speed | `test_speed`, `speed_test_count` | Yes | Yes | Yes | Planned | Planned |
| Ask full servers again | `full_retries` | Yes | Yes | Yes | Planned | Planned |
| Netflix, Disney+ and Prime Video | | Yes | Yes | Yes | Planned | Planned |
| Check the best servers for Netflix with the user's own account, or pause that and stay signed in | `use_account`, `account_checks`, `account_on_connect` | Yes | Yes | Yes | Planned | No |
| Switch the Netflix profile, or try several in turn and see which of them work | `first_profile_only` | Yes | Yes | Yes | Planned | No |
| Learn from others which servers work with Netflix, and tell them | `share_checks` | Yes | Yes | Yes | Planned | No |
| Services of single countries | `extra_services`, `removed_services`, `test_local` | Yes | Yes | Yes | Later | Planned |

## Where servers come from

| Feature | Settings | Windows | Mac | Linux | Android | iPhone |
| --- | --- | --- | --- | --- | --- | --- |
| VPN Gate and its mirrors | `use_mirrors` | Yes | Yes | Yes | Planned | Planned |
| VPNBook, Riseup and servers of other users, all on at first | `sources`, `format` | Yes | Yes | Yes | Later | Planned |
| Own OpenVPN profiles | | Yes | Yes | Yes | Later | Planned |
| Own WireGuard profiles | | Yes | Later | Yes | Later | Planned |
| A browser window through Tor | `use_tor` | Yes | Yes | Yes | No | No |

## Hosting a server

| Feature | Settings | Windows | Mac | Linux | Android | iPhone |
| --- | --- | --- | --- | --- | --- | --- |
| Share the own internet connection, after clear warnings | `host_accepted` | Yes | Yes | Yes | No | No |
| Limits for guests and their speed, and a port that stays the same or is chosen by the host | `host_guests`, `host_speed`, `host_port` | Yes | Yes | Yes | No | No |
| Open the port in the router, and say why others cannot come | | Yes | Yes | Yes | No | No |
| Open and close the computer's own firewall | | Yes | System | No | No | No |
| Connect to servers that other users host | | Yes | Later | Yes | Later | No |

The server itself has been tried on Windows and Linux. Hosting with the whole app has not been tried on Linux or a Mac yet.

## The advanced view

| Feature | Settings | Windows | Mac | Linux | Android | iPhone |
| --- | --- | --- | --- | --- | --- | --- |
| Table of all servers, sorting, details | `advanced`, `hidden_columns` | Yes | Yes | Yes | No | No |
| Columns and side panel as wide as the user likes | `column_widths`, `side_width` | Yes | Yes | Yes | No | No |
| Filters and search | `filters` | Yes | Yes | Yes | No | No |
| Hide servers | `hidden` | Yes | Yes | Yes | No | No |
| Save a server's profile for another program | | Yes | Yes | Yes | No | Planned |
| Connection log | | Yes | Yes | Yes | Later | No |

## The app itself

| Feature | Settings | Windows | Mac | Linux | Android | iPhone |
| --- | --- | --- | --- | --- | --- | --- |
| Nine languages | `language` | Yes | Yes | Yes | Planned | Planned |
| Further languages, added from the project's page on GitHub | | Yes | Yes | Yes | Later | Later |
| Light and dark | `theme` | Yes | Yes | Yes | Planned | Planned |
| Settings in a file, or synced through the user's own cloud folder | `sync_folder`, `changed` | Yes | Yes | Yes | Later | No |
| New versions found, also when asked to in *About*, and installed from inside the app | `check_updates` | Yes | Later | Yes | System | No |
| Install and update OpenVPN and WireGuard | `skipped_program` | Yes | No | System | No | No |
| Control everything from a terminal | | Yes | Yes | Yes | No | No |
| Report a problem, without addresses and logins | | Yes | Yes | Yes | Planned | No |
| No administrator rights for the app itself | | Yes | Yes | Yes | System | No |

On Linux, only the portable version installs a new version by itself; the installed one opens the download page,
and so does the Mac version. OpenVPN is part of the Mac app, so there is nothing to install there.

## Where it is in the code

"Shared" files know nothing about the system they run on, or about windows on the screen. They are what
another version has in common with this one.

| Files | Shared | Purpose |
| --- | --- | --- |
| `servers.py`, `config.py`, `sources.py`, `web.py` | Yes | Lists of servers, and profiles made only of checked values |
| `tunnel.py`, `traffic.py`, `tester.py`, `netcheck.py` | Yes | Testing servers |
| `services.py`, `netflix.py` | Yes | What to ask each streaming service |
| `confirmed.py` | Yes | What signed-in members saw, and the shared list of it |
| `signin.py`, `browser.py` | Partly | Signing in to a service in a browser window |
| `filters.py`, `countries.py`, `i18n.py`, `languages.py` | Yes | Filtering, country names, translations |
| `storage.py`, `backup.py`, `problems.py` | Yes | Saved data, settings on several computers, reports |
| `host.py`, `guests.py`, `relay.py`, `directory.py`, `router.py` | Yes | Hosting a server, and the public list of them |
| `engine.py`, `wireguard.py`, `programs.py` | Partly | Running and installing the real VPN programs |
| `helper.py`, `rights.py`, `killswitch.py`, `cutting.py`, `splittunnel.py`, `layers.py`, `inbound.py`, `routes.py`, `unix.py`, `system.py` | No | What each system does in its own way |
| `updates.py`, `tor.py` | Partly | New versions; the browser through Tor |
| `window.py`, `choosing.py`, `connecting.py`, `hosting.py`, `updating.py`, `background.py`, `tray.py` | Desktop | Deciding what happens when |
| `terminal.py`, `commands.py`, `line.py`, `words.py`, `connection.py`, `listed.py`, `offers.py`, `sharing.py`, `program.py` | Desktop | The command `yabaivpn`; see [COMMANDS.md](COMMANDS.md) |
| `simple.py`, `hostpage.py`, `advanced.py`, `table.py`, `columns.py`, `settings.py`, `dialogs.py`, `accuracy.py`, `widgets.py`, `globe.py`, `motion.py`, `theme.py` | Desktop | What you see |
