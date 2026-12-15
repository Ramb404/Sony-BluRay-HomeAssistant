# Setup

[Documentation index](README.md) · [Project README](../README.md)

## Install

> Tested and working on the **Sony UBP-X700** and **BDP-S3700**, and reported working on a **BDP-S6700**. Other models are untested, and the **BDP-S470 is not
> currently supported**. See [Troubleshooting](troubleshooting.md#supported-models).

1. In HACS, search for **Sony UBP** and download it (or copy `custom_components/sony_ubp` into your Home Assistant
   `custom_components` folder, see the README), then restart.
2. Turn the player **on**, then *Settings > Devices & services > Add integration > Sony UBP / BDP-CE*.
3. Choose whether to search for the player automatically (see below) or enter its IP address by hand
   (give it a DHCP reservation). The player shows a **PIN on the TV**; enter it.

## Power

- **On:** Wake-on-LAN. Requires **Remote Start** to be enabled in the player's network settings.
- **Off:** the `Power` button, which is a toggle. It is only sent when the player is up.
- **State:** the player counts as on when it answers on the network. Off or fully shut down means it does not answer. If Quick Start is enabled on the player, turn on **I have enabled Quick Start on the player** in the options and an unplugged player shows as unavailable instead of off (see [Troubleshooting](troubleshooting.md#quick-start-setting)).
- After a power command the integration polls every 5 s for about a minute so the UI follows boot and shutdown.

## Auto discovery

Setup starts with a **Find the player automatically** switch, on by default.

- **On:** Home Assistant lists the players it finds on your network. Pick one, then enter the PIN. While this is on, the
  stored IP address follows the player if its address changes.
- **Off:** you type the IP address yourself, and the address is never changed automatically.

A player can also appear on its own under *Devices & services > Discovered*; use **Ignore** there to hide it.
You can change the switch later in the integration's options. Discovery uses SSDP, so Home Assistant needs to be on the
same network segment and the player needs to be on. If nothing is found you are offered manual entry.

## Requirements

Home Assistant **2025.3.0** or newer. The tests run against that version and the latest one on every change.

## Icon

The integration ships Home Assistant's Sony brand images in `custom_components/sony_ubp/brand/`. Home Assistant
2026.3 or newer is needed to show local brand images; older versions show the generic icon.
