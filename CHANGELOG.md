# Changelog

## 0.1.1 - alpha - UNTESTED

> **This release is untested.** It has the same status as 0.1.0: only automated tests against a simulated player
> (38 tests) have passed, and the polling changes below have not been run on a real player.

### What's new since 0.1.0

- Two polling intervals instead of one: while the player is on (default 10 s) and while it is off (default 30 s).
  Recommended minimums are 5 s and 15 s, but they are advice only. Any value above zero is accepted and a warning is
  logged below the recommendation. A previous single `scan_interval` is read as the "on" interval.
- Home Assistant's Sony icon and logo are shipped with the integration (shown on Home Assistant 2026.3 or newer).
- HACS and hassfest validation workflows, plus a test workflow, to prepare for the default HACS list.
- Manifest now has the code owner, documentation link and issue tracker.
- README: polling and icon sections, Quick Start notes.

The rest of this file is the 0.1.0 changelog, unchanged.

## 0.1.0 - alpha - UNTESTED

> **This release is untested.** The Home Assistant integration has never been run in a real Home Assistant instance or
> controlled a real player. Only automated tests against a simulated player (38 tests) have passed. The underlying
> protocol behavior was checked by hand with the `tools/sonytool` program on a single UBP-X700, not through this integration.

### Added (all untested on real hardware through Home Assistant)

- Media player: power on (Wake-on-LAN), power off (the Power toggle, sent only when the player is up), play, pause, stop,
  next, previous, app launcher through the source list, and the `sony_ubp.eject` service.
- Remote entity with all 43 remote commands.
- Sensors and binary sensors: power, content active, disc present, disc format, activity, and diagnostics.
- Buttons: Eject, Home, Top menu.
- Setup with PIN pairing, re-pairing, reconfigure, and separate polling intervals for when the player is on (default 10 s) and off (default 30 s).
  Recommended minimums only (5 s and 15 s), no enforced minimum. A previous single `scan_interval` is read as the "on" interval.
- Auto discovery with a setup switch (on by default): discovered players are listed and the stored address follows the
  player when it changes. **Untested on a real network**; it did not work from the author's PC during manual testing, so
  manual entry may be needed.
- Diagnostics download with the PIN, address and MAC redacted.
- Sony brand images shipped locally (shown on Home Assistant 2026.3 or newer).
- HACS and hassfest validation workflows.
- `tools/sonytool`, a command-line program for testing the protocol.

### Known untested areas

- Everything above, running inside Home Assistant.
- Wake-on-LAN from Home Assistant, and waking with Quick Start off and Remote Start on.
- Which remote buttons actually work, beyond Home, Confirm, Eject, Play, Pause, Advance, Power and Top Menu.
- Behavior with a UHD or Blu-ray disc (only a DVD was tried).
- Pairing after a reboot or firmware update.

### Known limits

- Play and pause cannot be told apart; "playing" means a disc or app is up.
- Disc titles and artwork are not available.
- The Power toggle has no cooldown, so two quick turn-offs send two toggles.
