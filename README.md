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
| `media_player` | Power on/off, play, pause, stop, next, previous, **app launcher** (source list), `play_media` for YouTube, `sony_ubp.eject` service. State is `off`, `idle` (home screen) or `playing` (a disc or an app is up; apps are found by a periodic check you can change or turn off, see [troubleshooting](docs/troubleshooting.md)). |
| `remote` | Every button on the player's remote via `remote.send_command` (`Play`, `TopMenu`, `Num5`, `Netflix`, ...). Case-insensitive; raw IRCC codes also work. Supports `num_repeats` and `delay_secs`, and `PlayYouTube:<video, playlist or link>` to open a specific YouTube video or playlist (also via `media_player.play_media`). See [Remote commands](docs/remote-commands.md) for the full list of known commands. Your player may not support all these commands, or may have additional commands. |
| `binary_sensor` | None by default. If you turn on *Show diagnostic sensors* in the options you get three diagnostics: **Power**, and the raw CERS `viewing` and DIAL signals (see [troubleshooting](docs/troubleshooting.md)). |
| `sensor` | **Disc format** (e.g. `UHD BD-ROM`, `DVD VIDEO`, `No disc`) and **Activity** (`off` / `home` / `content`). |
| `button` | Eject, Home, Top menu. |
| `event` | **Events**: power on or off, disc inserted or removed, content started or stopped, for [automations](docs/automations.md). |

Automation triggers (no extra entities): power on or off, disc inserted or removed, content started or stopped. See [automations](docs/automations.md).

## Supported Devices

This integration has been on the following models. **Only these models are confirmed to work**:

| Model | Status |
| --- | --- |
| Sony UBP-X700 | Works. Everything tested. |
| Sony BDP-S3700 | Works. Everything tested. |
| Sony BDP-S6700 | Works. |
| Sony BDP-S3100 | Works, automatic discovery may not work. Basic commands tested. |
| Sony UBP-X800M2 | **Limited mode only** (apps, YouTube commands and Wake-on-LAN only). Sony disabled control ports on this model. |
| Sony BDP-S1700 | **Limited mode only** (apps, YouTube commands, and Wake-on-LAN only). It has no control ports to pair with.|

Other players may work but are **untested**. A player that is not on this list may fail to set up. Players released around the same time are expected to function properly.

### Currently not working

- **Sony BDP-S470:** setup fails with "could not reach the player". This model is **not currently supported**. Support is being looked into. It may work in limited mode ([limited mode](docs/setup.md#limited-mode)).

Not sure about your model, or it isn't listed? Run the test tool and open an issue with its report. It takes about 10 minutes and is the fastest way to get a model added: see [testing](docs/testing.md). If you own an X800 (non-M2), better support than other players have is likely possible. Please run the testing tool and make an issue with its results.

Using this with a player that is not in this list? Please [open an issue](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/issues/new/choose) with the model number and whether it works.

## Quick install

1. In HACS, search for **Sony UBP** (or use the HACS button at the top), download it and restart Home Assistant.
2. Turn the player **on**, then add the integration with the button below, or go to *Settings > Devices & services > Add integration > Sony UBP / BDP-CE*.

   [![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=sony_ubp)
3. Pick the player (or enter its IP address) and enter the **PIN shown on the TV**.

Setting a static IP address for the player is recommended. Requires Home Assistant **2025.3.0** or newer.

## Manual install

If you don't use HACS:

1. Download this repository (or the latest release) and copy the `custom_components/sony_ubp` folder into the `custom_components` folder inside your Home Assistant configuration directory (the one that contains `configuration.yaml`). Create `custom_components` if it doesn't exist. You should end up with `config/custom_components/sony_ubp/manifest.json`.
2. Restart Home Assistant.
3. Add the integration as described in Quick install, steps 2 and 3.

## Configuration

Open *Settings > Devices & services > Sony UBP / BDP-CE > Configure* to change these options.

| Option | What it does |
| --- | --- |
| Polling interval while on | How often (seconds) Home Assistant asks the player for its state while it is on. Default 10, recommended minimum 5. |
| Polling interval while off | How often (seconds) it checks whether the player has come back while it is off. Default 30, recommended minimum 10. |
| Keep the address up to date automatically | Uses discovery to follow the player if its IP address changes. Turn it off if your network blocks SSDP or you use a static IP. |
| I have enabled Quick Start on the player | Tell the integration the player keeps its network on in standby. An unplugged player then shows as unavailable instead of off. |
| Advanced: Look for an open app every (seconds) | While no disc or built-in video player is active, the integration checks the player's apps (Netflix, YouTube, ...) at this interval to detect an open one. Default 60, 0 turns it off. Lower values notice apps sooner but send more requests to the player, which can make it slow to respond or time out on older models. Higher values or 0 are gentler; the player is then only seen as playing a disc or the video player. |
| Advanced: Show diagnostic sensors | Adds the *Power*, *CERS viewing* and *DIAL video player running* diagnostic sensors, which are hidden by default. Useful for troubleshooting. |

See [Polling](docs/polling.md) for more on the intervals.

## Limitations

- This integration views top menu, play, and pause states as one state. This is a limitation with the player's protocol.
- If the player is in the settings menu when attempting to pair, it will be unsuccessful.
- Power on control requires **Remote Start** and **Quick Start Mode** to be enabled on the player.

## Documentation

All details are in the [docs](docs/README.md) folder:

- [Setup](docs/setup.md): install, pairing, power, auto discovery
- [Remote commands](docs/remote-commands.md): the known buttons (43 so far; your player may have more or fewer)
- [Polling](docs/polling.md): on and off intervals
- [Troubleshooting](docs/troubleshooting.md): known limits, Quick Start, common problems
- [Protocol notes](docs/protocol.md): what was observed on the player
- [Testing and development](docs/testing.md): `sonytool` and the automated tests
