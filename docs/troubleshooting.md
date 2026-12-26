# Troubleshooting

[Documentation index](README.md) · [Project README](../README.md)

## Supported models

See [Supported models](supported-models.md) for what has been tested and what does not work.

## Setup and network problems

### Reporting a setup failure

Setup shows one of these messages:

- **Error: Device is unavailable. Diagnostic: Port 50001 refused, Port 50002 timeout.** The device is reachable but some of
  its ports refuse connections (`refused`) or do not answer (`timeout`). If you just turned it on, wait a minute and try again.
- **Error: Device is unavailable. Check the IP address and make sure the device is on.** Nothing answered on any port.
- **Error: Device is not currently supported. Reason: ...** Something answered, but not like a known Sony player.
- **Setup failed. Reason: ...** Any other failure. Please open an issue with the whole message and the model of your player.

The same details are written to the Home Assistant log. A [test tool](testing.md) report helps even more.

### Wake-on-LAN stopped working after a network change

Wake-on-LAN needs the player's own network address (MAC). A player on Ethernet and the same player on Wi-Fi report different
addresses. When Home Assistant starts or the integration reloads with the player **on**, it reads the address the player
reports now and uses it if it differs from the stored one. So if turning the player on stopped working after you changed how it
connects, turn it on by hand once, then reload the integration (*Settings > Devices & services > the three dots > Reload*).

This applies to full control. A limited-mode player keeps the MAC address it had at setup, so delete it and add it again.

If the switch also changed the player's IP address, use *Reconfigure* and enter the new one. It asks you to confirm that it
is the same player, then keeps its entities and automations and uses the new MAC address. This works in limited mode too.
Discovery may also offer the player as a new one; ignore that and use *Reconfigure*.

"That address belongs to a different player" means another player you have already added uses that address. If you added the
same player a second time, delete the second one first.

## Known limits

These are properties of the player, not bugs (see the protocol notes):

- **Play vs. pause cannot be detected.** `playing` means a disc or an app is up: its menu, playing, or paused all look the same.
- **No disc title or artwork** is exposed, only the format.
- **Polling is deliberately gentle.** The player's network stack gets unreliable under heavy polling or overlapping commands. See [Polling](polling.md).
- Picking an app in the source list **restarts it** if it is already running.
- The player must be on while you add it.

### Quick Start setting

Quick Start mode (fast boot) may make the player's behavior less predictable: In limited testing, `viewing` went missing while
DIAL still reported the player running. The integration treats a
disc as active if **either** signal says so, so it works either way. If you see odd behavior, try turning Quick Start off. Quick Start is required for power on commands.

**Telling "off" from "unplugged".** With Quick Start **off**, a player in standby and an unplugged player look identical
(nothing answers), so both show as off. With Quick Start **on**, a player in standby still answers on the network, so
Home Assistant can tell the difference. In the integration's options, turn on **I have enabled Quick Start on the player**.
Then standby shows as **off**, and a player that answers nothing at all (unplugged or off the network) shows as
**unavailable**. Leave the option off if Quick Start is disabled on the player. Players added before this option existed get a one-time
item under *Settings > Repairs* that asks the question; answering it saves the option.

### New remote commands found

At every start the integration asks the player for its list of remote commands (the same list the `cmds` test tool prints) and compares it with the
commands it supports. If the player lists commands the integration does not know, one item appears under *Settings > Repairs* with their names. Use its
link: it opens a GitHub report with your model, the command names and codes already filled in, so you only need to submit it. Nothing is blocked or changed meanwhile.

The item stays, also after a restart, until you ignore it. It goes away by itself once the integration supports every command in it. A command that shows up later, for example after a firmware update, raises a new item even if you ignored the old one. To check without restarting, tick *Scan for unused commands now* under *Advanced* in the player's options (the player must be on); it also brings back an ignored item. Limited-mode players are not scanned.

## Common problems

- *Entity shows off but the player is on:* check the IP address (*Reconfigure*) and that nothing else is hammering the player.
- *Re-authentication request:* the player forgot Home Assistant. Turn it on and enter the PIN it shows.
- *Turn on does nothing:* enable **Remote Start** and **Quick Start** on the player, and make sure Home Assistant is on the same LAN segment as the player.
- **Three diagnostic sensors are hidden by default:** *Power*, *CERS viewing* and *DIAL video player running*. They show the raw signals the integration
  combines into the *Activity* sensor, and are only useful when something looks wrong. To add them, open *Settings > Devices & services*, choose
  the player's integration entry, *Configure*, and open **Advanced** and tick **Show diagnostic sensors**. Untick it to remove them again. Until it is ticked they
  do not exist, so the device page shows no Diagnostic section. Players set up earlier lose them when the integration updates, and get
  them back the same way.
- Download diagnostics from the device page when reporting a problem; the PIN, IP and MAC are redacted.

## Open apps (Netflix, YouTube, Prime Video and others)

The player does not say which app is open. The only sign is each app's own status, and reading it takes one request per app (about ten),
so the integration does this sparingly:

- It only looks while the player is on and no disc or built-in video player is playing, and then once per **Look for an open app every**
  seconds (*Configure > Advanced*, 60 by default).
- When an app is found, the media player shows `playing` with the app as its source, and only that app is checked on each normal poll until it closes.
- When the setting is `0`, apps are never looked for and the player shows as idle while one is open.

Drawbacks of looking for apps:

- The player's network stack is fragile and the scan is extra traffic, about ten requests per interval. A very small interval is at your own risk.
- One slow app can delay an update by a few seconds. In testing, one app (Spotify) once took longer than 4 seconds to answer.
- A newly opened app can take up to the interval to be noticed. While the player is idle it can therefore show as idle for up to a minute after you open an app.
- Apps that are not in the player's app list are never found. Apps that stop without the player noticing can show as open until the next poll.
