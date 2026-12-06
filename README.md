# Sony UBP / BDP-CE Blu-ray Player for Home Assistant (alpha)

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

### Power

- **On:** Wake-on-LAN. Requires **Remote Start** to be enabled in the player's network settings.
- **Off:** the `Power` button, which is a toggle. It is only sent when the player is up.
- **State:** the player counts as on when it answers on the network. Off or fully shut down means it does not answer.
- After a power command the integration polls every 5 s for about a minute so the UI follows boot and shutdown.

## Remote commands

Use these names with `remote.send_command` (case-insensitive). Raw base64 IRCC codes are also accepted.

```yaml
action: remote.send_command
target:
  entity_id: remote.ubp_x700_remote
data:
  command: [Down, Down, Confirm]
  delay_secs: 0.4
```

| Group | Commands |
| --- | --- |
| Navigation | `Up`, `Down`, `Left`, `Right`, `Confirm`, `Return`, `Home`, `Options`, `TopMenu`, `PopUpMenu`, `Display` |
| Playback | `Play`, `Pause`, `Stop`, `Rewind`, `Forward`, `Prev`, `Next`, `Replay`, `Advance`, `Eject` |
| Numbers | `Num0`, `Num1`, `Num2`, `Num3`, `Num4`, `Num5`, `Num6`, `Num7`, `Num8`, `Num9` |
| Color keys | `Red`, `Green`, `Yellow`, `Blue` |
| Audio / video | `Audio`, `SubTitle`, `Angle`, `Mode3D`, `Karaoke` |
| Other | `Netflix`, `Favorites`, `Power` |

That is all 43 commands. The player's own command list matched this table exactly, but only some of the buttons have been
pressed on real hardware (Home, Confirm, Eject, Play, Pause, Advance, Power and Top Menu). The rest are **untested**.
`Power` is a toggle; prefer the media player's turn on / turn off.

## Install

1. Copy `custom_components/sony_ubp` into your Home Assistant `custom_components` folder (or add this repo
   to HACS as a custom repository) and restart.
2. Turn the player **on**, then *Settings > Devices & services > Add integration > Sony UBP / BDP-CE*.
3. Choose whether to search for the player automatically (see below) or enter its IP address by hand
   (give it a DHCP reservation). The player shows a **PIN on the TV**; enter it.

## Auto discovery

Setup starts with a **Find the player automatically** switch, on by default.

- **On:** Home Assistant lists the players it finds on your network. Pick one, then enter the PIN. While this is on, the
  stored IP address follows the player if its address changes.
- **Off:** you type the IP address yourself, and the address is never changed automatically.

A player can also appear on its own under *Devices & services > Discovered*; use **Ignore** there to hide it.
You can change the switch later in the integration's options. Discovery uses SSDP, so Home Assistant needs to be on the
same network segment and the player needs to be on. If nothing is found you are offered manual entry.

## Polling

*Settings > Devices & services > Sony UBP > Configure* has two intervals, in seconds:

| Option | Default | Recommended minimum |
| --- | --- | --- |
| While the player is **on** | 10 | 5 |
| While the player is **off** | 30 | 15 |

The minimums are advice only. Any value above zero is accepted, and a warning is logged if you go below the
recommendation. Lower values can make the player unresponsive. After a power command the integration polls every 5 s
for about a minute regardless. An older single `scan_interval` setting is read as the "on" interval.

## Known limits

These are properties of the player, not bugs (see the protocol notes):

- **Play vs. pause cannot be detected.** `playing` means a disc or app is up: its menu, playing, or paused all look the same.
- **No disc title or artwork** is exposed, only the format.
- **Polling is deliberately gentle.** The player's network stack gets unreliable under heavy polling or overlapping commands. See *Polling* below.
- Picking an app in the source list **restarts it** if it is already running.
- The player must be on while you add it.

### Quick Start setting

Quick Start mode (fast boot) may make the player's behavior less predictable: In limited testing, `viewing` went missing while
DIAL still reported the player running. The integration treats a
disc as active if **either** signal says so, so it works either way. If you see odd behavior, try turning Quick Start off. Quick Start is required for power on commands.

## Icon

The integration ships Home Assistant's Sony brand images in `custom_components/sony_ubp/brand/`. Home Assistant
2026.3 or newer is needed to show local brand images; older versions show the generic icon.

## Troubleshooting

- *Entity shows off but the player is on:* check the IP address (*Reconfigure*) and that nothing else is hammering the player.
- *Re-authentication request:* the player forgot Home Assistant. Turn it on and enter the PIN it shows.
- *Turn on does nothing:* enable **Remote Start**, and make sure Home Assistant is on the same LAN segment as the player.
- Download diagnostics from the device page when reporting a problem; the PIN, IP and MAC are redacted.

## Test tool

`tools/sonytool` is the small command-line program used to verify the protocol on real hardware (pairing,
status probes, a gentle `lite` poller, button sending, DIAL apps, Wake-on-LAN). If you are interested in testing your player, especially if it is of a similar, but different model, build a Windows exe with
`GOOS=windows GOARCH=amd64 go build -o sonytool.exe .` from that folder.

## Development

```
python -m venv venv && venv/bin/pip install pytest-homeassistant-custom-component
venv/bin/python -m pytest
```

The tests run the real client and coordinator against a simulated player (`tests/mock_player.py`).
They have not been run against real hardware by CI; the protocol behavior comes from manual testing on one UBP-X700.
