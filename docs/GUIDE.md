# Guide

Everything the app does, in detail. The [README](../README.md) has the short version, and
[COMMANDS.md](COMMANDS.md) every command for the terminal.

## Safety, the kill switch and updates

Volunteers run these servers. They can see which sites you visit, and many keep logs. Do not use
them for banking or anything private, and follow the law where you live. If the connection drops
for good, the app warns you and your normal connection comes back, unless you turn on the kill
switch in *Settings → Connection*: it then blocks the internet until you connect again or choose
*Unblock the internet*. Your home network stays reachable. It uses the firewall of your
system, and checks that it really blocks; if your firewall is off or run by another program, it says so
and stays off. Restarting the computer always unblocks the internet.

When it starts, and now and then while it runs, the app asks GitHub whether a newer version exists. If one does, a button at the top
installs it: the app downloads it, checks it against the SHA-256 that GitHub lists for it, closes,
updates itself and starts again. On a Mac, and for the Linux package, it opens the download page
instead. Turn the question off in *Settings → General*. To ask at any time, choose *More → About → Check for updates*.

## Install with Nix

To try the app without installing it: `nix run github:YABAI-INC/yabai-inc-vpn`. OpenVPN, WireGuard and Tor come with it.

On NixOS, add it to your flake. The module also sets up polkit, which asks for your password when you connect:

```nix
{
  inputs.yabai-net-vpn.url = "github:YABAI-INC/yabai-inc-vpn";

  outputs = { nixpkgs, yabai-net-vpn, ... }: {
    nixosConfigurations.my-computer = nixpkgs.lib.nixosSystem {
      modules = [
        ./configuration.nix
        yabai-net-vpn.nixosModules.default
        { programs.yabai-net-vpn.enable = true; }
      ];
    };
  };
}
```

On NixOS the app cannot connect without the module, as only the system can give it the rights. Elsewhere, your system needs
polkit with `pkexec`. Your desktop has to have a window that asks for passwords, as most do; a bare window manager may
need a polkit agent.

Update it with `nix flake update yabai-net-vpn`. The update button only opens the download page here, and *Start with the
computer* is not offered.

## Programs that were open before connecting

Windows only. When OpenVPN connects with leak protection on, the app ends the connections that programs opened earlier.
Otherwise a browser could go on showing websites your own country. Downloads and calls in progress are interrupted. This
does not happen if you choose which apps use the VPN.

Some websites remember your earlier address all the same. Restarting the browser solves that.

## Choose which apps use the VPN

Windows only. An option for advanced users, in *Settings → Apps*. Either everything uses the VPN except the apps
you list, or only those apps do: watch in one browser, for example, while games and downloads
keep your normal connection. It needs a driver, which is installed when you turn this on, or by the
installer if you tick it there. It is the
[open-source driver of Mullvad VPN](https://github.com/mullvad/win-split-tunnel), signed by them; this app is
not affiliated with Mullvad. If Mullvad's own app is installed, this option cannot be used. If the
connection drops and the kill switch blocks the internet, apps that go around the VPN stay online, but may not find
new websites until you are connected again.

## Add a language

Nine languages come with the app. For others, open *Settings → General → Get more languages…*, choose
*Add*, then *Save*. Those are machine translations, so expect rough wording. They are downloaded from this project's page on GitHub, and renewed when the app is
updated.

## Sync settings across devices

*Settings → Data* syncs your settings and favourites through your own account with Google Drive,
OneDrive, Dropbox or a similar service: choose a folder that its program syncs. The app itself has no
accounts. It stores one small file there, and the newest change wins. To move them by hand,
use *More → Save settings to a file*. Imported VPN profiles contain keys and passwords, so they are left out
unless you set a password, which encrypts them.

## Host a server

The *Host view* shares your internet connection, so that other users of this app can see the internet from your
country. It is off until you turn it on there. Think about it first:

- **Guests' activity appears to come from you.** Websites, your internet provider and the police see your address.
- They use your bandwidth and your data. You choose how many may come at once and how fast they may be.
- Your address and country are in a public list while you host.
- Many internet providers, workplaces and schools forbid it, and so do some countries.

Guests cannot reach your home network or this computer's own services, and TCP port 25, which spam is sent through,
is closed to them. So that you have something to show if somebody asks, the app writes to `guests.log` in its
data folder which address was connected when, and deletes that after 90 days. It does not note what guests visit.

Others must be able to reach your computer. The app asks your router to open a port (UPnP) and Windows' firewall
to let guests in, and undoes both when you stop. If the router refuses, forward the port that the view shows, for UDP and
TCP. Behind a second router, that is needed on both. If your internet provider shares one address among several customers,
hosting is not possible.

The app chooses a free port the first time and keeps it. You can choose another one there, and it says at once if
another program uses it, or if this computer does not allow it. If your router needs it for another device, that is
shown once you host. Connecting to a VPN ends hosting, and quitting the app does too; closing the
window does not, and says so.

Guests find these servers among all others, as *Settings → Server sources → YABAI INC. community* is on at first. The hosts are strangers like VPN Gate's
volunteers, so the same caution applies. Connecting to them needs WireGuard.

## Where the servers come from

VPN Gate's own list is always used. The rest can be turned on and off in *Settings → Server sources*:

| Source | At first | Good to know |
| --- | --- | --- |
| VPN Gate's mirror sites | On | Each lists different servers. The app asks four mirrors of different owners once each, at most every 30 minutes, and leaves one that refuses alone for a day. Servers not signed by VPN Gate are left out |
| [VPNBook](https://www.vpnbook.com/) | On | United States, Canada, United Kingdom, Germany, France. Its published login is filled in for you. Streaming services often recognise it |
| [Riseup](https://riseup.net/vpn) | On | France, Netherlands, Canada, United States. A non-profit that lives from donations: please give something if you use it |
| YABAI INC. community | On | Other users who [host a server](#host-a-server). Connecting needs WireGuard, so "Choose for me" leaves them out without it |
| [Tor](https://www.torproject.org/) | Off | **Only for browsing, not a VPN.** See below |
| Your own profiles | – | *More → Import VPN profiles* adds OpenVPN (`.ovpn`) and WireGuard (`.conf`) files from any VPN service you have an account with |

On Windows, imported profiles and their passwords are saved encrypted for your user, so a portable copy cannot
take them to another computer. On Linux and Mac they are in a folder that only your user can open.
Connecting with a WireGuard profile needs [WireGuard](https://www.wireguard.com/install/) (on Linux,
the package `wireguard-tools`); testing it does not.

**Tor** adds a button to the advanced view that opens one separate Chrome, Edge or Brave window through Tor, in the chosen
country if Tor has a way out there. Every other window, app and game keeps your usual address. The
first use downloads the Tor Project's own program (about 25 MB), which is checked before it is run. It
is slow, and most streaming services refuse it. An ordinary browser can still be recognised by its
settings, so use [Tor Browser](https://www.torproject.org/download/) if you need strong anonymity.

Few countries have many Tor exits: of about 3,000, Germany had 385 and Japan 2 when this was
written, and Russia, which blocks Tor, none. The app counts them once Tor runs and says at once if
the chosen country has none.

**With a free account elsewhere**, more servers can be added as your own profiles: Proton VPN and
URnetwork both let you download a WireGuard file, and the settings link to the right pages.
This app is not affiliated with any of these services.

## Advanced view

![The advanced view: a table of all servers with status, ping, speed and streaming services](images/advanced.png)

Shows every server with its ping, real speed, streaming services, address, users and more.

- Hold Shift and turn the mouse wheel to move sideways.
- Drag the edge of a column title to make the column wider, or double-click it to fit its texts. Drag the gap
  beside the panel on the right to resize that, too. Both are remembered; right-click the titles to restore them.
- Filter by several countries and several services at once: servers must work with all of the
  ticked services, or with at least one. The arrows of a number leave out a few servers with each
  press. *Tests passed* is the share of your own earlier tests in which a server worked. *More filters* has speed, ping, users, uptime, tests
  passed, protocol, status, source, favourites and whether websites see the listed country. Filters are
  remembered. Sort by any column.
- In the search box every word must match, and `-word` leaves out what contains it: `ocn -udp`.
- Right-click a server to mark it as a favourite, hide it, copy its address or save its profile.
  Right-click the column titles to choose columns. Each service offered in the settings has a
  column. The star, country and server name stay in place while the table scrolls sideways.
- Test only the servers you selected, or everything that is shown. Services you filter by are
  tested too. Hold the pointer over a "–" to see why there is no value.
- *Settings* has the services to check, the number of simultaneous tests, time limits, DNS servers, leak protection,
  reconnecting and more. *Restore defaults* there is only for the open page; the arrow beside it does all.

| Status | Meaning |
| --- | --- |
| Works | The server let the app in and carried traffic |
| Server full | The server is running but full. It refused several attempts, so its speed and services could not be tested. Places often free up, so try again later |
| No traffic | It answered, but nothing came through. Common in Russia, where networks seem to silence VPNs |
| Offline | It did not answer |
| Login refused | The user name or password of one of your own profiles is wrong |

Servers that did not work are hidden at first. A button below the list says how many there are of each
kind, and shows them. *Reset filters* hides them again.

Only the most promising servers have a speed, because timing every one would take minutes and
slow the others down. *Test selected* times the servers you select, and *Settings → Testing* sets
how many are timed otherwise.

## How servers are tested

The app logs in to every server at the same time with a small OpenVPN client of its own, opens web
pages from there, and times a download through the best ones. Your own internet connection is not
redirected, so you stay online. VPN Gate also publishes speeds, but they say little about what you
will get, so they are not used.

## Streaming services

The main screen tests the services ticked there: **Netflix, Disney+ and Prime Video** at first.
Servers that work with more of them come first. *Settings → Streaming services* decides which
services are offered on the main screen and have a column in the advanced view; any of them can be
taken off, and these, which exist only in some countries, added. A newly added one is ticked if
the chosen country has it. The advanced view also tests every service of a server's own country:

| Country | Services |
| --- | --- |
| Australia | 7plus, 9Now, ABC iview, Network 10, SBS On Demand |
| Canada | CBC Gem, ICI Télé |
| France | Canal+, France.tv, Molotov, TF1+ |
| Germany | Sky, ZDF |
| Hong Kong | ViuTV |
| India | SonyLIV, ZEE5 |
| Italy | RaiPlay |
| Japan | ABEMA, d Anime Store, DMM TV, FOD, Lemino, radiko, TELASA, TVer, U-NEXT |
| Russia | Amediateka, Channel One, ivi, Wink |
| South Korea | KBS, MBC, SBS, TVING, Watcha |
| Spain | RTVE Play |
| Taiwan | Hami Video, KKTV |
| Thailand | Monomax |
| United Kingdom | BBC iPlayer, ITVX |
| United States | Fubo, NBC, Paramount+, Peacock, Pluto TV, The CW |
| Vietnam | Galaxy Play, VieON |
| France, Germany | ARTE |
| Hong Kong, Indonesia, Malaysia, Philippines, Singapore, Thailand | Viu |
| Several countries | DAZN |
| Several countries | Rakuten TV |

Most of these were seen to give the right answer both inside and outside their country. For ITVX,
Canal+, Molotov, Sky, Rakuten TV, RaiPlay, RTVE Play, Hami Video, KKTV, SonyLIV, ZEE5 and
Viu, only the refusal has been seen, because no suitable server was available.

| Result | Meaning |
| --- | --- |
| Works | Netflix showed everything to a signed-in account, yours or another user's, within the last day |
| May work | Netflix accepts visitors from the server. It may still refuse members; see below |
| Likely works | The service accepts the server, in the right country |
| Right country | The service sees the right country, but does not say yet if it accepts a VPN |
| Wrong country | The service sees a different country from the one listed |
| Country unknown | The service answered, but did not say which country it sees |
| Originals only | Netflix has recognised the VPN and offers only its own titles |
| Blocked | The service has recognised the VPN and refuses it |
| Test failed | There was no clear answer. The service may still work |

Prime Video never gets further than *Right country*: it checks for VPNs only when a video starts.

You need no account for this. The app asks each service one small question that its own
website or player asks too. This is unofficial. It cannot promise that a video will play, and a
check may stop working when a service changes its website.

### Increase test accuracy for Netflix

Netflix refuses many servers only once you are signed in: you then see its own productions and little else. Tests
without an account cannot notice that. In one of ours, 5 of 13 servers that had passed them turned out to be
refused. *Increase test accuracy*, on the main screen and in *Settings → Testing*, finds out for sure:

1. Sign in on Netflix's own page, in a window of Chrome, Edge or Brave that the app opens and closes again. The app
   does not read your password. It keeps the session, readable only by you, until you choose *Sign out*.
2. Choose the profile you watch with. Netflix is stricter with some profiles than with others in the same account.
3. From then on, each test ends by asking Netflix through the best servers, one after another, whether your profile
   may watch titles that are not Netflix's own. It stops after three that work.

**Switching profiles.** The *Netflix profile* button on the main screen, and in *Settings → Testing*, changes the
profile without signing in again. The servers are then tested anew. *Refresh the list* there finds profiles that you
made since.

**Profile cycling.** Each server refuses different profiles. Turn on *Profile cycling* in the same list, and tick
several profiles or *Select all*. If Netflix refuses one of them on a server, the app tries the next, and the server
counts as working when one does. Point at the underlined *Netflix* beside a server to see which profiles work (✓), which are refused
(✕) and which were not checked (–). The search stops at the first
profile that works. To check all of them on each server, turn off *Profile cycling: stop at the first profile that
works* in *Settings → Testing*. Once you are connected, the app names those that work. It cannot change the profile in your browser: choose one of these there yourself. Profiles locked with a PIN cannot
be used.

**This is at your own risk.** [Netflix's terms](https://help.netflix.com/legal/termsofuse) forbid automated access and
allow it to put an account on hold or end it. It does not publish how many checks are too many. That is why the app
checks only five servers in each test, and at most five times as many in a day. *Settings → Testing* changes the
five to anything from 1 to 15. With profile cycling, the same number of servers can take several times as many
questions, so tick only profiles that you use.

**To stop for a while,** turn off *Check servers with your Netflix account* in *Settings → Testing*. The app then sends
nothing from your account, and you stay signed in for when you turn it on again.

After connecting, the app checks the streaming services again, but without your account: it relies on what the test
found. *Also check with your account after connecting*, in *Settings → Testing*, asks Netflix with each chosen
profile every time. It is off at first, to spare your account questions that are rarely needed.

Results are shared with other users through a small list, unless you turn that off. The list gets the server's address
and whether it works, and nothing about you or your account. Everybody's app uses the list, also without an account.
A server stays on it as working for a day and as refused for three, and leaves it earlier if others find that it no
longer works.

## What gets installed

The actual connection is made by [OpenVPN](https://openvpn.net/community-downloads/). It is part of the
Mac app. On Windows and Linux it has to be installed, and the portable versions offer to do that if it
is missing.

Changing where your internet traffic goes needs administrator rights. The app itself never has them:
a small helper does only that part. With the installed app, Windows asks once, during setup, and Linux only
when you install the package. A Mac and the portable versions ask when you first connect after starting the app.

Up to version 0.10 the app was called Immersion VPN, and up to 1.1.1 YABAI-INC VPN. An update keeps your settings: the names of its data
folder, its program file and its helper have stayed the same for that reason.
