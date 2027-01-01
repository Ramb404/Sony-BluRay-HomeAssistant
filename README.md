# Sony Blu-ray Player Home Assistant Integration

[![Hassfest](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/hassfest.yml/badge.svg)](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/hassfest.yml)
[![HACS Validation](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/hacs.yml/badge.svg)](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/hacs.yml)
[![Tests](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/tests.yml/badge.svg)](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/actions/workflows/tests.yml)
[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Ramb404&repository=Sony-BluRay-HomeAssistant&category=integration)

Local control of Sony Blu-ray and Ultra HD Blu-ray players from Home Assistant.

## What you get

| Entity | What it does |
| --- | --- |
| `media_player` | Power on/off, play, pause, stop, next, previous, **app launcher** (source list), `play_media` for YouTube, `sony_ubp.eject` service. State is `off`, `idle` (home screen) or `playing` (a disc or an app is up; apps are found by a periodic check you can change or turn off, see [troubleshooting](docs/troubleshooting.md)). |
| `remote` | Every button on the player's remote via `remote.send_command` (`Play`, `TopMenu`, `Num5`, `Netflix`, ...). Case-insensitive; raw IRCC codes also work. Supports `num_repeats` and `delay_secs`, and `PlayYouTube:<video, playlist or link>` to open a specific YouTube video or playlist (also via `media_player.play_media`). See [Remote commands](docs/remote-commands.md) for the full list of known commands. Playback and navigation buttons are always sent; the others only if your player lists them, or if you [add them in the options](docs/remote-commands.md#sent-only-if-your-player-lists-them). Your player may also have additional commands: see [how to list your player's commands](docs/remote-commands.md#list-commands-your-player-supports). |
| `binary_sensor` | None by default. If you turn on *Show diagnostic sensors* in the options you get three diagnostics: **Power**, and the raw CERS `viewing` and DIAL signals (see [troubleshooting](docs/troubleshooting.md)). |
| `sensor` | **Disc format** (e.g. `UHD BD-ROM`, `DVD VIDEO`, `No disc`) and **Activity** (`off` / `home` / `content`). |
| `button` | Eject, Home, Top menu. |

Automation triggers (no extra entities): power on or off, disc inserted or removed, content started or stopped. See [automations](docs/automations.md) for more information.

## Supported Devices

Most Sony Blu-ray players either work or are expected to work. Some only work in limited mode, and the **BDP-S470 does not work** yet. Six models are confirmed to have at least partial functionality. See [Supported models](docs/supported-models.md) for the list.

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

## Languages

Available in ten languages. See [Languages](docs/languages.md).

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

## Removal

1. Go to *Settings > Devices & services > Sony UBP / BDP-CE*, open the menu (three dots) next to the player and choose **Delete**. Repeat for each player.
2. To remove the integration itself, remove it in HACS. For a manual install, delete the `config/custom_components/sony_ubp` folder.
3. Restart Home Assistant.

On the player, you can also remove Home Assistant from the list of registered remote devices in its network settings.

## Documentation

More detailed information is in the [docs](docs/README.md) folder.
