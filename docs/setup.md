# Setup

[Documentation index](README.md) · [Project README](../README.md)

## Install

> Tested and working on the [supported models](supported-models.md). Other models are untested, and the **BDP-S470 is not
> currently supported**.

1. In HACS, search for **Sony UBP** and download it (or copy `custom_components/sony_ubp` into your Home Assistant
   `custom_components` folder, see the README), then restart.
2. Turn the player **on**, then *Settings > Devices & services > Add integration > Sony UBP / BDP-CE*.
3. Choose whether to search for the player automatically (see below) or enter its IP address by hand
   (give it a DHCP reservation). The player shows a **PIN on the TV**; enter it.
   Leave the player on its **Home screen**, with no disc or app running. If no PIN appears, go to the Home screen, close the
   setup window and try again.

## Limited mode

To get full control later, open the player's menu (the three dots) and choose *Reconfigure*, then *Pair for full control*, and enter the PIN shown on the TV. This works once the player's control ports answer, for example after turning on the network settings above. Nothing needs to be removed or added again.

Limited mode also appears when pairing is possible but you choose *Skip pairing (not recommended)* on the PIN step. It shows a warning first. Skipping is not recommended: you lose most control of the player.

Some models (reported on a **UBP-X800M2**) answer on the network but keep the ports used for pairing, status and the remote buttons **closed**. The **BDP-S1700** goes further: a full TCP scan found only the two app-launcher ports (50201 and 50202), and the UDP scan only the usual discovery port, and it has no *Home Network Access Control* menu item. It has no control interface at all, so limited mode is the most it offers. It works there (confirmed on a player, including turning it on with Wake-on-LAN with *Remote Start* on; turning it off is not possible). If the
app launcher still answers, setup offers **limited mode** instead of failing, after showing the limits and asking you to tick a box.

**First try the player's own settings** (not every model has them, the BDP-S1700 does not). In *Network Settings* turn **Auto Home Network Access Permission** on, open **Home Network Access Control** and allow
devices, and make sure **Remote Start** is on. Restart the player and add it again. If the control ports open, you get normal, full setup.

What limited mode gives you:

- opening apps (Netflix, YouTube and others) from the source list, and YouTube videos and playlists (`media_player.play_media`, see [remote commands](remote-commands.md#play-a-youtube-video-or-playlist))
- whether the built-in video player or an app is open, found by asking the player (apps about once a minute, see [Open apps](troubleshooting.md#open-apps-netflix-youtube-prime-video-and-others))
- turning the player on with Wake-on-LAN (needs Remote Start and Quick Start). The `media_player.turn_on` action always sends it, even if the player still shows as on. Home Assistant's own power button only appears while the player is shown as off. For a button that is always there, tick *Quick Start* in the player's options: a **Wake** button then appears (limited mode only).

What it does **not** give you:

- remote buttons (arrows, Enter, play, pause, stop and so on) or turning the player off
- disc information, eject, the tray state, or the Disc format sensor
- a reliable on/off state: the player shows as **on** whenever it answers on the network, even in network standby. Only a player that answers nothing (off the network or unplugged) shows as off.

The only entities are the media player and the Activity sensor, plus the **Wake** button if *Quick Start* is ticked. If the player's control ports start answering later, a Repairs notice (checked when the integration loads) tells
you to open the player's menu, choose *Reconfigure*, then *Pair for full control*. Limited mode is new, so please
report how it goes on [GitHub](https://github.com/Ramb404/Sony-BluRay-HomeAssistant/issues) with the model and software version.

## Power

- **On:** Wake-on-LAN. Requires both **Remote Start** and **Quick Start** to be enabled on the player.
- **Off:** the `Power` button, which is a toggle. It is only sent when the player is up.
- **Quick Start:** the last setup step asks whether it is enabled on the player. It can be changed later in the options.
- **State:** the player counts as on when it answers on the network. Off or fully shut down means it does not answer. A player that was on has to miss two checks in a row before it shows as off (see [Polling](polling.md#when-the-player-shows-as-off)). If Quick Start is enabled on the player, turn on **I have enabled Quick Start on the player** in the options and an unplugged player shows as unavailable instead of off (see [Troubleshooting](troubleshooting.md#quick-start-setting)).
- After a power command the integration polls every 5 s for about a minute so the UI follows boot and shutdown.

## Auto discovery

Setup starts with a **Find the player automatically** switch, on by default.

- **On:** Home Assistant lists the players it finds on your network. Pick one, then enter the PIN. While this is on, the
  stored IP address follows the player if its address changes.
- **Off:** you type the IP address yourself, and the address is never changed automatically.

A player can also appear on its own under *Devices & services > Discovered*; use **Ignore** there to hide it.
A **limited-mode** player is not found by this search. With the switch on in its options, Home Assistant instead
recognises its network card (MAC address) when the player asks the router for an address, and updates the stored IP
address. This needs Home Assistant's DHCP discovery to see the player on the network, and the address the player
reports for Wake-on-LAN to be the one it connects with. If you set the player up by typing its address, the switch is
off: tick it in the options. A DHCP reservation in your router is still the surest choice.

You can change the switch later in the integration's options. Discovery uses SSDP, so Home Assistant needs to be on the
same network segment and the player needs to be on. If nothing is found you are offered manual entry.

## Requirements

Home Assistant **2025.3.0** or newer. The tests run on every change and once a week, against that version and the newest one the Home Assistant test tool supports.

## Icon

The integration ships Home Assistant's Sony brand images in `custom_components/sony_ubp/brand/`. Home Assistant
2026.3 or newer is needed to show local brand images; older versions show the generic icon.
