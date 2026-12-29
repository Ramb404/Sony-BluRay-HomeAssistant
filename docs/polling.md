# Polling

[Documentation index](README.md) · [Project README](../README.md)


*Settings > Devices & services > Sony UBP > Configure* has two intervals, in seconds:

| Option | Default | Recommended minimum |
| --- | --- | --- |
| While the player is **on** | 10 | 5 |
| While the player is **off** | 30 | 10 |

The minimums are advice only. Any value above zero is accepted, and a warning is logged if you go below the
recommendation. Lower values could make the player unresponsive. After a power command the integration polls every 5 s
for about a minute regardless. An older single `scan_interval` setting is read as the "on" interval.

## When playback shows as stopped

The checks of an open app and of the built-in video player work the same way: one unanswered check is ignored, and two in a row count as stopped. An answer that says it is closed counts at once.

## When the player shows as off

A busy player can miss a single check, so a player that was on has to miss two in a row before it shows as off (or
unavailable). The second check comes one normal "on" interval later. There is no second check when:

- with full control, the player refuses the connection, which is what a player in standby with Quick Start does
- *Power* was pressed from Home Assistant in the last minute
