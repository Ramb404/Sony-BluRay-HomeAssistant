# Sony UBP / BDP-CE Blu-ray Player for Home Assistant

[![Hassfest](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/hassfest.yml/badge.svg)](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/hassfest.yml)
[![HACS Validation](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/hacs.yml/badge.svg)](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/hacs.yml)
[![Tests](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/tests.yml/badge.svg)](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/tests.yml)
The integration is in the default HACS store.

[![Open your Home Assistant instance and show the Sony UBP / BDP-CE integration inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Ramb404&repository=Sony-BluRay-HomeAssistant&category=integration)

1. In HACS, search for **Sony UBP** (or use the button above), download it and restart Home Assistant.
2. Turn the player **on**, then add the integration with the button below, or go to *Settings > Devices & services > Add integration > Sony UBP / BDP-CE*.

   [![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=sony_ubp)
3. Pick the player (or enter its IP address) and enter the **PIN shown on the TV**.

Setting a static IP address is recommended. Requires Home Assistant **2025.3.0** or newer.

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
| Polling interval while off | How often (seconds) it checks whether the player has come back while it is off. Default 30, recommended minimum 15. |
| Keep the address up to date automatically | Uses discovery to follow the player if its IP address changes. Turn it off if your network blocks SSDP or you use a static IP. |
| I have enabled Quick Start on the player | Tell the integration the player keeps its network on in standby. An unplugged player then shows as unavailable instead of off. |
| Show diagnostic sensors | Adds the *Power*, *CERS viewing* and *DIAL video player running* diagnostic sensors, which are hidden by default. Useful for troubleshooting. |
| Advanced: Look for an open app every (seconds) | While no disc or built-in video player is active, the integration checks the player's apps (Netflix, YouTube, ...) at this interval to detect an open one. Default 60, 0 turns it off. Lower values notice apps sooner but send more requests to the player, which can make it slow to respond or time out on older models. Higher values or 0 are gentler; the player is then only seen as playing a disc or the video player. |

See [Polling](docs/polling.md) for more on the intervals.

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
