# Commands

`yabaivpn` controls the app from a terminal: everything its window can do, for the keyboard, for scripts
and for computers without a screen.

```
yabaivpn connect JP          connect to the best server in Japan
yabaivpn status              what is going on
yabaivpn disconnect          end the connection
yabaivpn quit                close the app, too
```

`yabaivpn --help` lists all commands, and `yabaivpn connect --help` explains one.

## Get it

| You have | Do this |
| --- | --- |
| Windows, installed | Tick *Add the command yabaivpn* during setup, then open a new terminal |
| Windows, portable | Download `yabaivpn.exe` too, and put it in the same folder as the portable app. Start it there with `.\yabaivpn` |
| Linux, installed | Nothing: the package brings it |
| Linux, portable | Use the app itself: `./YABAI-INC-VPN-Portable status` |
| Mac | Add this line to `~/.zshrc`: `alias yabaivpn="'/Applications/YABAI-INC VPN.app/Contents/MacOS/ImmersionVPN'"` |

## How it works

The command and the window are one app, so they always agree. If the app is not running, a command starts it in the
background, without its window, and it stays until `yabaivpn quit`. Closing the terminal does not end the connection.
`status`, `disconnect`, `quit` and `folder` never start it. *Connect when the app starts* does not count when a
command starts it.

The first command asks once whether you understand who runs the servers. Connecting may need administrator rights
in the same way as in the window: Windows, a Mac or Linux then shows its usual question.

The terminal speaks only English, whatever the language of the window, so that scripts work everywhere.

## Connecting

| Command | What it does |
| --- | --- |
| `status` | The connection, the address websites see, the streaming services and the data used. `--watch` goes on and shows every change |
| `connect` | To the best server in the chosen country. `connect JP` or `connect Japan` chooses the country first, `connect vpn123456789` takes that server. `--last` takes the last one, `--filtered` the best that the filters allow. `--no-wait` returns at once |
| `disconnect` | Ends the connection |
| `check` | Asks the streaming services again over the connection |
| `open netflix` | Opens a streaming service in the browser |
| `unblock` | Unblocks the internet after the kill switch has blocked it |

Ctrl+C while `connect` or `test` is waiting cancels it.

## Servers

| Command | What it does |
| --- | --- |
| `country` | Shows the chosen country; `country JP` chooses one, `country none` none |
| `countries` | Lists the countries that have servers |
| `servers` | Lists servers as the filters allow. `--all` ignores the filters, `--country JP` and `--search "ocn -udp"` narrow the list, `--sort speed` and `--descending` order it, `--limit 0` shows all, `--csv FILE` writes a table |
| `server NAME` | Everything about one server. `--save FILE` saves its profile for another program |
| `test` | Tests the servers of the chosen country. `test JP KR`, or names of servers, tests those; `--filtered` those that the filters allow; `--stop` stops |
| `refresh` | Downloads the list again |
| `favourites` | Lists them; `favourites add NAME` and `favourites remove NAME` change them |
| `hidden` | The servers that are never shown: `hidden add NAME`, `hidden remove NAME`, `hidden clear` |
| `filter` | Shows the filters of the advanced view. `filter countries=JP,KR min_speed=10` sets some, `filter min_speed=` clears one, `filter --reset` all |
| `columns` | Lists the columns of the advanced view; `columns show NAME` and `columns hide NAME` choose them |
| `forget` | Forgets all test results |

## Services, sources and profiles

| Command | What it does |
| --- | --- |
| `services` | Lists the streaming services. `services tick NAME` and `services untick NAME` choose what servers should work with, `services add NAME` and `services remove NAME` what the app offers |
| `sources` | Lists where servers come from; `sources on NAME` and `sources off NAME` choose |
| `profiles` | Lists your own VPN profiles; `profiles import FILE` and `profiles remove NAME`. `--username` is for those that need a login, and the password is asked for |
| `host` | Shows whether you [host a server](GUIDE.md#host-a-server) for others, and how that goes; `host start` and `host stop`. The first start explains the risks and asks. `settings set host_port 45671` chooses the port, 0 a free one. `host again` checks at once whether others can reach you |
| `tor` | Shows the browser window through Tor; `tor start` and `tor stop`. Turn it on first with `settings set use_tor on` |

## The app

| Command | What it does |
| --- | --- |
| `settings` | Lists the settings. `settings kill_switch` shows one, `settings set kill_switch on` changes it, `settings reset kill_switch` restores it and `settings reset --all` all of them. Signing in to Netflix, which `account_checks` is about, needs the window. `settings save FILE` and `settings load FILE` move them, with `--without-profiles` if your VPN profiles should stay out |
| `sync` | Shows the folder that syncs settings; `sync OneDrive` or `sync FOLDER` chooses one, `sync off` none. If it already has settings, say `--theirs` or `--mine`. `--with-profiles` includes your VPN profiles, protected by a password |
| `apps` | Which apps use the VPN, on Windows: `apps all`, `apps skip FILE` (all but this), `apps only FILE`, `apps add FILE`, `apps remove FILE`. `apps running` lists open ones |
| `log` | The connection log; `-n 20` shows the last lines, `--follow` goes on |
| `install` | `install openvpn`, `install wireguard`, or `install driver` for choosing apps |
| `uninstall driver` | Removes that driver |
| `update` | Looks for a new version; `--install` installs it |
| `report` | Opens a form in the browser to report a problem |
| `folder` | Where the app keeps its data |
| `window` | `window show`, `window hide`, `window simple`, `window advanced`, `window host` |
| `quit` | Disconnects and closes the app |

## Scripts

Every command takes these:

| Option | Meaning |
| --- | --- |
| `--json` | The answer as JSON. With `--watch` and `--follow`, one object per line |
| `-y`, `--yes` | Says yes to every question. Without it, and without anybody to answer, the answer is no |
| `--password-stdin` | Reads a password that is needed from the standard input, so that it is not in the list of commands |

The answer goes to the standard output; progress, questions and errors go to the standard error. With `--json`, an error is
`{"error": "…"}` on the standard output.

| Exit code | Meaning |
| --- | --- |
| 0 | Done |
| 1 | It failed, and the message says why |
| 2 | The command was not understood |
| 130 | Stopped with Ctrl+C |

PowerShell, with the three fastest servers in Japan that have been tested:

```powershell
yabaivpn test JP
yabaivpn servers --country JP --sort speed --descending -n 3 --json | ConvertFrom-Json
```

Linux and Mac, running something only while connected:

```sh
yabaivpn connect JP && ./my-script.sh; yabaivpn disconnect
```

## Who can use it

Only you. The app listens on a line inside your computer, never on the network, and needs a key from its
data folder that is new at each start.
