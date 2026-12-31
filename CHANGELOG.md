# Changelog

## Unreleased

- Only playback and navigation buttons are sent when the player does not list them. Number, colour, audio/video, `Netflix`, `Favorites` and `Power` buttons sent with `remote.send_command` now need to be in the player's command list, or be added under *Advanced > Buttons to send even if not listed* in the options, or the action fails with an error. *Turn off* is unaffected.
- Dutch and Polish setup screens and notices show line breaks instead of a literal `\n`.
- Setup says to leave the player on its Home screen before pairing, and what to do if no PIN appears.
- Error messages from actions and *Enter an address manually* in setup are shown in your Home Assistant language.
- After *turn on*, the faster checking starts right away instead of after the next slow check, so the player shows as on sooner.
- Test tool version 20: the older-player check (`oldplayer`, for players such as the BDP-S470) probes much more. It follows the
  addresses in the player's own description file, registers using the names and modes that other libraries for players of this
  age use (including the names Sony's Media Remote app used), tries port 80 when it is open, finishes a PIN if the player asks
  for one, and tries a remote button without pairing if everything is refused.
- On newer Home Assistant versions the `sony_ubp.eject` action exists as soon as the integration starts, even if no player loaded.
- The *Activity* sensor values (off, home screen, content) are shown in your Home Assistant language. The underlying values are unchanged, so automations keep working.
- Setup and docs now say that turning the player on needs Quick Start.
- A MAC address typed without colons is accepted; setup shows it formatted and asks to confirm.
- Setup now ends by asking whether Quick Start is enabled on the player (unticked by default).
- A player that moved between Ethernet and Wi-Fi can be kept: *Reconfigure* asks to confirm it is the same player instead of refusing its new network address. Entities and automations stay.
- A player that was on now has to miss two checks in a row before it shows as off, so one slow or "busy" reply no longer shows the player as off. With full control, a refused connection and turning the player off from Home Assistant still show at once. Turning it off with its own remote can show one check later.
- A limited-mode player's IP address is now followed when it changes, if *auto discovery* is ticked in its options. No new entities.
- The *Home*, *Top menu* and *Wake* buttons are now named in your Home Assistant language. Existing entity IDs do not change; new installs in some languages get entity IDs in that language.
- Changing a limited-mode player's address with *Reconfigure* now checks that the new address leads to the same player.
- The MAC address field in setup now explains what it is for.
- Japanese translation (first draft, corrections from native speakers welcome).
- The diagnostics download now shows the open app, whether the player is in limited mode, and the remote commands the player lists.
- *Disc inserted* and *Disc removed* show up when you add a trigger for the player in newer Home Assistant versions. No new entities.
- Replaced a device lookup that stops working in Home Assistant 2027.8.
- Changing options no longer uses a reload method that Home Assistant is retiring (it warned "This will stop working in Home Assistant 2026.12.0"). Renaming the player's entry no longer reloads it on newer versions.
- Test tool version 18: new `oldplayer` command (also offered by the full report when the player answers HTTP 403 to everything, as the BDP-S470 does). It tries a few other address shapes and header variants, once at the player's normal screen and once with its *BD Remote Device Registration* screen open, and saves what the player answers. Version 17: if port 10000 is open, the full report now sends about 45 read-only requests to the player's JSON interface (the method lists, version lists, power status, system information, app list, volume, USB or storage content and more), one every 0.4 seconds, and stops if the player stops answering. Nothing is written or registered. Version 16: new `tray` command presses Eject for you and records what the player reports while the tray opens and closes, to find out whether the tray position can be read. Version 15: the `deeplink` command now also tests YouTube playlists (a playlist alone, starting at a chosen entry, with a start time, a Mix, and one of your own).

## v0.1.8

- The eight extra buttons a BDP-S3100 reports (BrowserBack, BrowserForward, BrowserBookmarkList, PartyOn, PartyOff, SEN, ZoomIn, ZoomOut: discontinued browser and streaming features) are now known: they are still accepted by name, but they no longer raise the "unknown commands" notice. Only names nobody has reported do.
- New option *Advanced > List the player's remote commands*: shows every remote command the player reports (and which ones were added because the integration had no built-in name), to use with `remote.send_command`. The player must be on.
- Remote commands the player itself lists, but the integration has no built-in name for, are now added automatically: `remote.send_command` accepts them by name (any capitalisation) and sends the player's own code. If the player was off at start, they are learned the first time it is seen on. Names the player does not list are still rejected before anything is sent. The Repairs notice stays, now saying they were added, so what they do can still be learned.
- Confirmed on a **BDP-S1700**: setup offers limited mode and it works. A full port scan shows the player only runs the app launcher, so limited mode is all it can do. Turning it on with Wake-on-LAN works there (Remote Start on); turning it off is not possible.
- Test tool version 18: new `oldplayer` command (also offered by the full report when the player answers HTTP 403 to everything, as the BDP-S470 does). It tries a few other address shapes and header variants, once at the player's normal screen and once with its *BD Remote Device Registration* screen open, and saves what the player answers. Version 17: if port 10000 is open, the full report now sends about 45 read-only requests to the player's JSON interface (the method lists, version lists, power status, system information, app list, volume, USB or storage content and more), one every 0.4 seconds, and stops if the player stops answering. Nothing is written or registered. Version 16: new `tray` command presses Eject for you and records what the player reports while the tray opens and closes, to find out whether the tray position can be read. Version 15: the `deeplink` command now also tests YouTube playlists (a playlist alone, starting at a chosen entry, with a start time, a Mix, and one of your own).

## v0.1.7

- A limited-mode player gets a **Wake** button that always sends Wake-on-LAN, whatever state the player is shown in. It appears only when *Quick Start* is ticked in the options (your statement that Remote Start is on). Full-control players do not get it.
- Limited mode: *turn on* now always sends Wake-on-LAN. Before, it did nothing when the app launcher was answering, which some players keep doing in standby (seen on a BDP-S1700). Home Assistant only shows its power button while the player is shown as off, so use the `media_player.turn_on` action if the button is missing.
- A player set up in limited mode (or with pairing skipped) can be paired later: open the player's menu, choose *Reconfigure*, then *Pair for full control* and enter the PIN. The limited-mode notice that full control may be available now points there instead of asking you to remove and re-add the player. If the control ports are still closed, it tells you which network settings to turn on.
- The PIN step has a *Skip pairing (not recommended)* box for people who want limited mode on a player that could be paired. It warns first that you lose most control (no remote buttons, no power off, no disc information). A player set up this way does not get the "full control may be available" notice.
- At every start the integration reads the player's own remote command list. If the player lists commands the integration does not support, one item
  appears under *Settings > Repairs* with their names. Its link opens a GitHub report with your model, the command names and codes already filled in.
  Nothing is blocked. The item stays across restarts until you ignore it, and goes away once the integration supports every command. A command that appears later (for example after a firmware update) raises a fresh item. *Advanced > Scan for unused commands now* checks right away and tells you whether it found anything. See [troubleshooting](docs/troubleshooting.md).
- The media player's title now shows what is up: **Home** on the home screen, the app's name in an app, **Blu-ray** or **DVD** for a disc.
- **Show diagnostic sensors** moved into the Advanced section of the options.
- The recommended minimum for the polling interval while off is now 10 seconds (was 15).
- Device triggers no longer depend on Home Assistant's internal event-trigger module, which may have stopped them being listed on newer Home Assistant versions.
- **Limited mode** for players that answer on the network but keep their control ports closed (reported on a UBP-X800M2): if pairing is impossible and the app launcher
  answers, setup explains the limits (and recommends enabling *Home Network Access Control*, *Auto Home Network Access Permission* and *Remote Start* on the player first), then
  lets you continue. Limited mode gives apps, YouTube video and playlist links, open-app detection and Wake-on-LAN, but no remote buttons, turning off, disc info or reliable on/off.
  A Repairs notice appears if the control ports answer later. See [setup](docs/setup.md#limited-mode).
- Test tool version 17: if port 10000 is open, the full report now sends about 45 read-only requests to the player's JSON interface (the method lists, version lists, power status, system information, app list, volume, USB or storage content and more), one every 0.4 seconds, and stops if the player stops answering. Nothing is written or registered. Version 16: new `tray` command presses Eject for you and records what the player reports while the tray opens and closes, to find out whether the tray position can be read. Version 15: the `deeplink` command now also tests YouTube playlists (a playlist alone, starting at a chosen entry, with a start time, a Mix, and one of your own).

## v0.1.6

- The integration now notices when an app (Netflix, YouTube, Prime Video and others) is open. The player does not report this, so it asks about each app
  about once a minute, only while the player is on and no disc is playing, and only checks the open app on normal polls. The media player then shows
  `playing` with the app as its source, and the content started and stopped triggers fire for apps too. The interval is an option under *Advanced*
  (*Configure*), where `0` turns app detection off. See [troubleshooting](docs/troubleshooting.md) for the drawbacks.
- Removed the **Content active** and **Disc present** binary sensors. The **Activity** sensor (`off` / `home` / `content`) and the **Disc format**
  sensor (`No disc` or the format) already say the same thing. They disappear from existing players on update; update any automations or
  dashboards that use them. The **Power** sensor is now a diagnostic sensor, hidden until *Show diagnostic sensors* is ticked, like the CERS and DIAL ones.
- Apps that share a name (the player's three "This Service will be terminated on 12/31/2026" placeholders) now each appear in the source list, with the end of their id added to tell them apart. They were collapsing into one entry.
- `PlayYouTube:` now also takes a YouTube playlist (a playlist id or link, optionally starting at an entry, or a video that carries on into its playlist) and a start time (`t=90`), and works from `media_player.play_media` with `media_content_type: youtube`. See [remote commands](docs/remote-commands.md).
- Test tool version 15: the `deeplink` command now also tests YouTube playlists (a playlist alone, starting at a chosen entry, with a start time, a Mix, and one of your own).

## v0.1.5

- The minimum Home Assistant version is now **2025.3.0** (it was listed as 2024.11.0, but the integration does not load before 2025.3). The
  tests now run against both the latest Home Assistant and 2025.3.0 on every push, so the stated minimum is checked.

- The two raw diagnostic sensors (*CERS viewing* and *DIAL video player running*) are now hidden by default, including for players that
  were already set up: they no longer exist unless you tick the new option **Show diagnostic sensors** (*Configure* on the integration).
  Unticking it removes them again. Download diagnostics still includes the same information. Automations that used these two sensors
  need the option turned on.

- New remote command `PlayYouTube:<video id>` for `remote.send_command`: opens a specific YouTube video on the player (a full YouTube link also works). See [remote commands](docs/remote-commands.md).

- New device triggers for automations, with no extra entities: power on or off, disc inserted or removed (with the disc format), and
  content started or stopped. They also fire a `sony_ubp_event` event on the Home Assistant bus. See [automations](docs/automations.md).

- German, French, Spanish and Simplified Chinese translations of the setup screens, options, error messages, the Quick Start prompt and the eject service.
  Six entity names (Power, Disc present, Disc format, Activity, Eject, Remote) and the automation trigger titles are translated too. Content active, Home, Top menu and the two diagnostic sensors stay in English, and sensor states such as "No disc" are never translated. New installs in these languages get entity IDs in that language. These are first drafts, so corrections from native speakers are welcome.

- *Download diagnostics* now includes the Quick Start setting and the last connection result: when the last successful poll was, and what the
  last failed one looked like (refused or no answer, with the error text; the IP address is replaced with "player").

- The Wake-on-LAN address now follows the player. When Home Assistant starts (or the integration reloads) with the player on, and the
  player reports a different Wake-on-LAN address than the one stored (for example after moving from Ethernet to Wi-Fi, or a mistyped
  address at setup), the reported one is used. Only the Wake-on-LAN address changes, never the player's identity, and an address that
  belongs to another configured player is never taken over.

- Test tool (version 10): new `notify` command in the interactive shell. It is a guided test of the player's "Notification" feature (UPnP
  event subscriptions, `getStatus` variants that might wait for changes, endpoint names), plus read-only checks of playback position,
  volume and the history list, and an optional test of typing text into the player. It saves a report to Downloads.
- Test tool (version 11): new `playback` command. It saves the full `getStatus` during playback (to look for a position or duration),
  tries more history-list classes, tests typing text into a text box that belongs to the player, and scans for read-only information pages.
- Test tool (version 14): new `whichapp` and `dlna` commands, and `deeplink` now also tries a YouTube start time and playlist and a Prime Video title.
- Test tool (version 13): new `deeplink` command, a guided test of whether the app launcher can open a specific YouTube video or Netflix title.
- Test tool (version 12): new `extras` command, a read-only scan of information pages and a retry of the text entry test on several keyboards.

## v0.1.4.1

- Fixed the Quick Start prompt in *Settings > Repairs* failing to open with "500 Internal Server Error". Existing players can now answer it.

## v0.1.4

- New option **I have enabled Quick Start on the player**. With it on, a player in standby still shows as off, but a player that
  answers nothing at all (unplugged or off the network) now shows as unavailable instead of off. This works because a
  UBP-X700 in standby with Quick Start on refuses connections and still answers the app-launcher port, while an unplugged
  one answers nothing. With the option off, behavior is unchanged. Players set up earlier get a one-time item in
  *Settings > Repairs* asking whether Quick Start is enabled; answer it (or leave it unticked) and the item goes away.

- New players are now named after the name you gave them on the player itself (for example "Family Room UHD Blu Ray")
  instead of the model number. Players already set up keep their current name; rename them in Home Assistant if you like.

- The device page now shows the player's generation (as reported by the player, for example 2017) as its hardware version, next to the model name. Players added earlier pick it up the next time Home Assistant starts with the player on.

- Setup now retries a failed probe (3 attempts, 3 s apart) before reporting an error, since players are slow to answer
  right after boot or a burst of discovery traffic. This also applies to the discovery list and to reconfigure.
- Setup errors are now more specific:
  - `Error: Device is unavailable. Diagnostic: Port 50001 refused, Port 50002 timeout.` when some of the player's ports
    refuse or do not answer (ports that answered are left out);
  - `Error: Device is unavailable. Check the IP address and make sure the device is on.` when nothing answers at all;
  - `Setup failed. Reason: <the error>. Please open an issue with this message and the model of your player.` for any other failure;
  - `Error: Device is not currently supported. Reason: <the error>. ...` when something answers but is not a known player.

  The ports are checked automatically and the details are also written to the Home Assistant log. Setup also retries
  a failed probe 3 times before reporting an error.

## v0.1.3

This release collects everything since v0.1.2: clearer setup errors, a wake fix, a new test tool and BDP-S3700 confirmation.

- Setup now tells apart three failures instead of always saying "could not reach the player": the connection was refused
  (nothing listening on the control port), the device answered but is not currently supported, and the player is busy. This
  should make reports from older models, such as the BDP-S470, much easier to act on.
- Fixed turn-on being ignored if it was the first wake within a minute of the machine starting (the cooldown clock was
  compared against zero).
- Issue templates for new-model and bug reports, a release workflow that checks the tag against the manifest version
  and attaches the test tool, and Dependabot for the GitHub Actions.
- `tools/sonytool` is now a guided, automatic test program: run it with no arguments (double-click the exe) and it scans the
  player's ports, dumps what every service answers, tests pairing, status in different playback states, buttons, standby and
  Wake-on-LAN, and saves a report to the Downloads folder. The interactive prompt is now `sonytool.exe shell`. Source and a
  Windows exe are in `tools/sonytool`; see its README.
- Also tested on a BDP-S3700: it reports the same 43 remote commands with identical codes, and everything tried works the same as on the UBP-X700.
- Pairing now says when the player is busy or still starting (it answers HTTP 503, seen on a BDP-S3700) instead of reporting
  that it could not be reached. Wait a minute and try again.

## v0.1.2

Tested on a UBP-X700. This is the release published as v0.1.2. Its manifest still said 0.1.1; that is fixed after it.

- The `docs/` folder, a shorter README with status badges, and separate `hassfest.yml`, `hacs.yml` and `tests.yml` workflows.
- Tests now install `async-upnp-client` (`requirements_test.txt`).
- Alpha labelling removed; the docs state that the integration and every remote button were tested on a UBP-X700.

## v0.1.1

Tested on a UBP-X700.

### What's new since v0.1.0

- Two polling intervals instead of one: while the player is on (default 10 s) and while it is off (default 30 s).
  Recommended minimums are 5 s and 15 s, but they are advice only. Any value above zero is accepted and a warning is
  logged below the recommendation. A previous single `scan_interval` is read as the "on" interval.
- Home Assistant's Sony icon and logo are shipped with the integration (shown on Home Assistant 2026.3 or newer).
- HACS and hassfest validation workflows, plus a test workflow, to prepare for the default HACS list.
- README: polling and icon sections, Quick Start notes.
- New `docs/` folder (setup, remote commands, polling, troubleshooting, protocol notes, testing). The README is now a short
  overview with status badges that links to it, and the manifest documentation link points to it.
- Workflows split into `hassfest.yml`, `hacs.yml` and `tests.yml`.

## v0.1.0 - initial release

Tested on a UBP-X700 in Home Assistant, including every remote button. The automated tests (simulated player) and
the `tools/sonytool` program were used along the way.

### Added

- Media player: power on (Wake-on-LAN), power off (the Power toggle, sent only when the player is up), play, pause, stop,
  next, previous, app launcher through the source list, and the `sony_ubp.eject` service.
- Remote entity with all 43 remote commands.
- Sensors and binary sensors: power, content active, disc present, disc format, activity, and diagnostics.
- Buttons: Eject, Home, Top menu.
- Setup with PIN pairing, re-pairing, reconfigure, and a polling-interval option.
- Auto discovery with a setup switch (on by default): discovered players are listed and the stored address follows the
  player when it changes.
- Diagnostics download with the PIN, address and MAC redacted.
- `tools/sonytool`, a command-line program for testing the protocol.

### Known limits

- Play and pause cannot be told apart; "playing" means a disc or app is up.
- Disc titles and artwork are not available.
- The Power toggle has no cooldown, so two quick turn-offs send two toggles.
