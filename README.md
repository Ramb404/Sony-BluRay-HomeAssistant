# Sony UBP / BDP-CE Blu-ray Player for Home Assistant (alpha)

[![Hassfest](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/hassfest.yml/badge.svg)](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/hassfest.yml)
[![HACS Validation](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/hacs.yml/badge.svg)](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/hacs.yml)
[![Tests](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/tests.yml/badge.svg)](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/tests.yml)

Local IP control for Sony's 2017-2018 era Blu-ray players (developed on a **UBP-X700**). No cloud, no
extra dependencies. Built on the protocol notes in
[kevinclark/sony-bdp-ip](https://github.com/kevinclark/sony-bdp-ip/blob/main/docs/PROTOCOL.md) and then
checked against a real player.

> **Status: alpha, untested.** This integration has only been exercised by automated tests against a simulated
> player. It has not been run in a real Home Assistant instance, and many features have not been tried on real hardware.
> Expect rough edges. See the [changelog](CHANGELOG.md).

## What you get

| Entity | What it does |
| --- | --- |
| `media_player` | Power on/off, play, pause, stop, next, previous, **app launcher** (source list), `sony_ubp.eject` service. State is `off`, `idle` (home screen) or `playing` (a disc/app is up). |
| `remote` | Every button on the player's remote via `remote.send_command` (`Play`, `TopMenu`, `Num5`, `Netflix`, ...). Case-insensitive; raw IRCC codes also work. |
| `binary_sensor` | **Power**, **Content active**, **Disc present**, plus diagnostics for the raw CERS `viewing` and DIAL signals. |
| `sensor` | **Disc format** (e.g. `UHD BD-ROM`, `DVD VIDEO`, `No disc`) and **Activity** (`off` / `home` / `content`). |
| `button` | Eject, Home, Top menu. |

## Quick install

1. Add this repo to HACS as a custom repository (category: Integration), install it and restart Home Assistant.
2. Turn the player **on**, then *Settings > Devices & services > Add integration > Sony UBP / BDP-CE*.
3. Pick the player (or enter its IP address) and enter the **PIN shown on the TV**.

Power on needs **Remote Start** enabled on the player.

## Documentation

All details are in the [docs](docs/README.md) folder:

- [Setup](docs/setup.md): install, pairing, power, auto discovery
- [Remote commands](docs/remote-commands.md): all 43 buttons
- [Polling](docs/polling.md): on and off intervals
- [Troubleshooting](docs/troubleshooting.md): known limits, Quick Start, common problems
- [Protocol notes](docs/protocol.md): what was observed on the player
- [Testing and development](docs/testing.md): `sonytool` and the automated tests
