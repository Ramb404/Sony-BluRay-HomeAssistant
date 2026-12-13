# Sony UBP / BDP-CE Blu-ray Player for Home Assistant

[![Hassfest](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/hassfest.yml/badge.svg)](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/hassfest.yml)
[![HACS Validation](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/hacs.yml/badge.svg)](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/hacs.yml)
[![Tests](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/tests.yml/badge.svg)](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/tests.yml)
[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Ramb404&repository=Sony-BluRay-HomeAssistant&category=integration)

Local IP control for Sony Blu-ray players. No cloud, no
extra dependencies. Used the protocol notes from [kevinclark/sony-bdp-ip](https://github.com/kevinclark/sony-bdp-ip/blob/main/docs/PROTOCOL.md) as a reference to understand the device's network interface, then independently determined the commands, status handling, and implementation details through testing and exploration.

## What you get

| Entity | What it does |
| --- | --- |
| `media_player` | Power on/off, play, pause, stop, next, previous, **app launcher** (source list), `sony_ubp.eject` service. State is `off`, `idle` (home screen) or `playing` (a disc or an app is up; apps are found by a periodic check you can change or turn off, see [troubleshooting](docs/troubleshooting.md)). |
| `remote` | Every button on the player's remote via `remote.send_command` (`Play`, `TopMenu`, `Num5`, `Netflix`, ...). Case-insensitive; raw IRCC codes also work. Supports `num_repeats` and `delay_secs`, and `PlayYouTube:<video id>` to open a specific YouTube video. |
| `binary_sensor` | **Power**, **Content active**, **Disc present**, plus, only if you turn on *Show diagnostic sensors* in the options, two diagnostics for the raw CERS `viewing` and DIAL signals (see [troubleshooting](docs/troubleshooting.md)). |
| `sensor` | **Disc format** (e.g. `UHD BD-ROM`, `DVD VIDEO`, `No disc`) and **Activity** (`off` / `home` / `content`). |
| `button` | Eject, Home, Top menu. |

Automation triggers (no extra entities): power on or off, disc inserted or removed, content started or stopped. See [automations](docs/automations.md).

## Supported Devices

This integration has been on the following models. **Only these models are confirmed to work**:

| Model | Status |
| --- | --- |
| Sony UBP-X700 | Works. Everything tested. |
| Sony BDP-S3700 | Works. Everything tested. |

Other players may work but are **untested**. A player that is not on this list may fail to set up. Players released around the same time are expected to function properly.

### Currently not working

- **Sony BDP-S470:** setup fails with "could not reach the player". This model is **not currently supported**. Support is being looked into.

Not sure about your model, or it isn't listed? Run the test tool and open an issue with its report. It takes about 10 minutes and is the fastest way to get a model added: see [testing](docs/testing.md).

Using this with a player that is not in this list? Please [open an issue](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/issues/new/choose) with the model number and whether it works.

## Quick install

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Ramb404&repository=Sony-BluRay-HomeAssistant&category=integration)

1. Add this repo to HACS as a custom repository (category: Integration) either from the above link or manually, install it and restart Home Assistant.
2. Turn the player **on**, then *Settings > Devices & services > Add integration > Sony UBP / BDP-CE*.
3. Pick the player (or enter its IP address) and enter the **PIN shown on the TV**.

Setting a static IP address is recommended. Requires Home Assistant **2025.3.0** or newer.

## Limitations

- This integration views top menu, play, and pause states as one state. This is a limitation with the player.
- If the player is in the settings menu when attempting to pair, it will be unsuccessful.
- Power on control requires **Remote Start** and **Quick Start Mode** to be enabled on the player.

## Documentation

All details are in the [docs](docs/README.md) folder:

- [Setup](docs/setup.md): install, pairing, power, auto discovery
- [Remote commands](docs/remote-commands.md): a list of all 43 buttons
- [Polling](docs/polling.md): on and off intervals
- [Troubleshooting](docs/troubleshooting.md): known limits, Quick Start, common problems
- [Protocol notes](docs/protocol.md): what was observed on the player
- [Testing and development](docs/testing.md): `sonytool` and the automated tests
