# YABAI-NET VPN

See the internet as it looks in another country. A free and simple app for Windows, Linux and Mac that finds
working servers for you, mostly from the volunteers of [VPN Gate](https://www.vpngate.net/). No account, nothing to pay, no
advertising.

<p align="center">
  <img src="docs/images/simple.png" width="49%" alt="The main screen: choose a country, and the three best servers are offered with their speed and the streaming services they work with">
  <img src="docs/images/connected.png" width="49%" alt="Connected: the country and address websites see, time and data used, and buttons that open the streaming services">
</p>

1. **Choose a country.** Its servers are tested in about 10 seconds.
2. **Pick one of the three best**, or press **Choose for me**. You see each server's real speed and whether Netflix, Disney+
   and Prime Video accept it. For Netflix, you can [sign in](docs/GUIDE.md#increase-test-accuracy-for-netflix) to be sure.

It also has an [advanced view](docs/GUIDE.md#advanced-view) with every server, a
[kill switch](docs/GUIDE.md#safety-the-kill-switch-and-updates), tests for
[services in many countries](docs/GUIDE.md#streaming-services), and
[choosing which apps use the VPN](docs/GUIDE.md#choose-which-apps-use-the-vpn) (Windows). It speaks English, Español,
Français, Deutsch, Português (Brasil), 日本語, 한국어, 简体中文 and 繁體中文, and
[42 more languages](docs/GUIDE.md#add-a-language) can be added.

> **Volunteers run these servers.** They can see which sites you visit, and many keep logs. Do not use them for banking
> or anything private, and follow the law where you live.

## Get it

Download a file from the [latest release](https://github.com/YABAI-INC/yabai-inc-vpn/releases/latest):

| File | For |
| --- | --- |
| `YABAI-NET-VPN-…-windows-setup.exe` | **Windows**, most people. Installs the app, and OpenVPN if you do not have it |
| `YABAI-NET-VPN-…-windows-portable.exe` | **Windows**, without installing. Keeps its data beside itself in `YABAI-NET-VPN-Data` |
| `yabaivpn.exe` | **Windows**, only to control the portable app [from a terminal](docs/COMMANDS.md). Put it in the same folder |
| `YABAI-NET-VPN-…-mac-apple.dmg` | **Mac** with an Apple chip (M1 or newer), macOS 12 or newer |
| `YABAI-NET-VPN-…-mac-intel.dmg` | **Mac** with an Intel processor, macOS 12 or newer |
| `YABAI-NET-VPN-…-linux-amd64.deb` | **Ubuntu 22.04, Debian 12, Linux Mint 21** or newer. Brings OpenVPN along |
| `YABAI-NET-VPN-…-linux-amd64-portable.tar.gz` | **Other Linux systems.** Unpack it and start `YABAI-NET-VPN-Portable`. Keeps its data beside itself |

With **Nix**, run `nix run github:YABAI-INC/yabai-inc-vpn`, or [install it on NixOS](docs/GUIDE.md#install-with-nix).

The files are not signed, so your computer may warn you:

- **Windows:** choose *More info*, then *Run anyway*.
- **Mac:** drag the app into *Applications* and open it. Close the message, open *System Settings → Privacy & Security*,
  scroll down and choose *Open Anyway*. This is needed once for each new version.

The Mac version has only been tried on GitHub's Macs so far, and cannot connect to WireGuard servers yet.

## Control it from a terminal

Everything the app does can also be typed:

```
yabaivpn connect JP          connect to the best server in Japan
yabaivpn servers -n 10       list servers
yabaivpn status              what is going on
yabaivpn quit                disconnect and close the app
```

**[All commands](docs/COMMANDS.md)**, and how to get `yabaivpn` on each system.

## Host a server

The *Host view* shares your internet connection, so that other users see the internet from your country. Think about it
first: what guests do looks like you did it, your address becomes public, and your internet provider may forbid it. The
view explains the risks before you start, and [the guide](docs/GUIDE.md#host-a-server) has the details.

## Problems

- **Could not connect:** try another server. They come and go all day, and many are full.
- **Connected, but no internet:** try another server, or turn off *Prevent location leaks* in
  *Settings → Connection*. With it off, websites may be able to see your real location.
- **Testing slows your internet down:** lower *Servers to test at once* in *Settings → Testing*.
- **No internet after the app ended unexpectedly:** start it again and choose *Unblock the internet*,
  or restart the computer.
- **Anything else:** *More → Report a problem* opens a form on GitHub with the technical details filled
  in. Addresses, names and logins are taken out, and you see everything before you send it.

## More

- [Guide](docs/GUIDE.md): every feature in detail
- [Commands](docs/COMMANDS.md): the app from a terminal
- [Features](docs/FEATURES.md) and [platforms](docs/PLATFORMS.md): what exists where, and what is planned
- [For developers](docs/DEVELOPMENT.md): run, test and build it

**About the name:** up to version 1.1.1 the app was called YABAI-INC VPN, and up to 0.10 Immersion VPN. Some of its files and
folders keep an old name, so that updates keep your settings. Each release also has files that start with `YABAI-INC-VPN`: the
same programs, for the update button of older versions.

## License

[MIT](LICENSE). YABAI-NET VPN is not affiliated with VPN Gate, OpenVPN, WireGuard, the Tor
Project, Mullvad or any streaming service. OpenVPN, WireGuard, Tor and Mullvad's driver are downloaded
from their makers and keep their own licenses. The Mac app contains an unchanged OpenVPN (GPL version 2) and
OpenSSL (Apache License 2.0), with their licenses and where to get the source. The font is
[Inter](https://rsms.me/inter/) (SIL Open Font License), and the flags are from [Flagpedia](https://flagpedia.net/).
