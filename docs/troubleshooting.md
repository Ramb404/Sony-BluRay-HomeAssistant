# Troubleshooting

[Documentation index](README.md) · [Project README](../README.md)

## Supported models

Confirmed working: **Sony UBP-X700** and **Sony BDP-S3700**. Anything else is untested.

**Sony BDP-S470 is not currently supported.** Setup reports "could not reach the player" (or "not currently supported").
If you have this model, please run the [test tool](testing.md) and open an issue with the report so support can be added.

### Reporting a setup failure

Setup shows one of these messages:

- **The player could not be reached. Check the IP address and make sure the player is on.** Nothing answered on any of the
  player's ports.
- **The player refused the connection on port(s): ...** The player is reachable but is not accepting connections on those
  ports. If you just turned it on, wait a minute and try again.
- **That device answered but is not currently supported.** It responded, but not like a known Sony player.
- **Setup failed for an unknown reason: ...** Please open an issue and paste the whole message.

The same details are written to the Home Assistant log. A [test tool](testing.md) report helps even more.

## Known limits

These are properties of the player, not bugs (see the protocol notes):

- **Play vs. pause cannot be detected.** `playing` means a disc or app is up: its menu, playing, or paused all look the same.
- **No disc title or artwork** is exposed, only the format.
- **Polling is deliberately gentle.** The player's network stack gets unreliable under heavy polling or overlapping commands. See [Polling](polling.md).
- Picking an app in the source list **restarts it** if it is already running.
- The player must be on while you add it.

### Quick Start setting

Quick Start mode (fast boot) may make the player's behavior less predictable: In limited testing, `viewing` went missing while
DIAL still reported the player running. The integration treats a
disc as active if **either** signal says so, so it works either way. If you see odd behavior, try turning Quick Start off. Quick Start is required for power on commands.

## Common problems

- *Entity shows off but the player is on:* check the IP address (*Reconfigure*) and that nothing else is hammering the player.
- *Re-authentication request:* the player forgot Home Assistant. Turn it on and enter the PIN it shows.
- *Turn on does nothing:* enable **Remote Start**, and make sure Home Assistant is on the same LAN segment as the player.
- Download diagnostics from the device page when reporting a problem; the PIN, IP and MAC are redacted.
