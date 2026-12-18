# Protocol notes

[Documentation index](README.md) · [Project README](../README.md)

What the integration talks to, and what was observed on real players (a **UBP-X700** and a **BDP-S3700**, which behave the same for everything tried). The original
protocol write-up this work started from is
[kevinclark/sony-bdp-ip](https://github.com/kevinclark/sony-bdp-ip/blob/main/docs/PROTOCOL.md).

## Interfaces used

| Interface | Port | Used for |
| --- | --- | --- |
| CERS | 50002 | `/getSystemInformation` (no auth), `/register` (PIN pairing), `/getStatus` (`viewing` and `disc`), `/getRemoteCommandList` |
| IRCC (SOAP) | 50001 | `X_SendIRCC` remote button presses, authenticated |
| DIAL 2.0 | 50202 | App list (`/appslist`), app state, launching apps |
| Wake-on-LAN | UDP 9 and 7 | Power on, needs **Remote Start** enabled |

Other ports seen open on both players: **50201** (the DIAL device description, `/dial.xml`) and **54400**. Port 54400 is an
HTTP server that answers every request I tried (GET, HEAD, OPTIONS, POST, UPnP SUBSCRIBE, and a ten-path probe) with
`400 Bad Request` and no body. The only identifying headers are `X-AV-Client-Info.sony.com` and
`X-AV-Physical-Unit-Info.sony.com`, which carry the model name. It is not used by this integration. Its purpose is
unconfirmed; the Sony AV headers suggest a DLNA content-streaming endpoint that needs a valid media URL.

DLNA (port 52323) was also examined and is not used: its transport state and events did not reflect playback.

## Pairing

`/register` takes the PIN shown on the TV as the HTTP Basic auth password (empty user name), plus
`X-CERS-DEVICE-ID` and `X-CERS-DEVICE-INFO` headers. The first request makes the player show a PIN; the second completes
pairing. The integration stores a generated client ID and the PIN.

## Observed behavior

- **Off or sleeping:** every port times out. The integration therefore treats "answers on CERS" as on and anything else as off.
- **Boot:** takes under a minute. Ports open slightly before the player accepts commands; a command sent right after
  boot was refused with a connection reset.
- **Playback state:** play, pause and menu cannot be told apart. `viewing` (CERS) and DIAL `running` both mean a disc or
  app is up, and both clear at the Home screen. The integration treats either as "content active".
- **Not useful:** AVTransport state and events and RenderingControl did not follow playback. IRCC `X_GetStatus` only echoes
  the last command.
- **Quick Start:** with it on, `viewing` sometimes went missing and the player was less reliable.
- **Standby with Quick Start on vs off (UBP-X700):** with Quick Start **on**, a player in standby keeps its network up. The
  control ports (50001, 50002, 52323) **refuse** the connection straight away, and the DIAL port (50202) still answers
  (`state` `stopped`, and it includes the player's MAC as `wolMac`). With Quick Start **off**, a player in standby answers
  nothing and every request times out, which is exactly what an unplugged player looks like. An unplugged player with Quick
  Start on was not tested, but it should time out on everything, since nothing is powered.
- **Fragility:** heavy polling, or overlapping wake/power commands, made the player's network stack unresponsive until it
  was rebooted. This is why all requests are serialised, polling is slow by default and power commands are guarded.

## How the integration uses this

- One request at a time (a lock in the client).
- Power off is only sent when the player is up; power on only sends Wake-on-LAN (with a short cooldown).
- Poll interval depends on whether the player is on or off, and speeds up to 5 s for about a minute after a power command.

All of this comes from manual testing on one player. Other models may differ.

## Dropped: Gracenote and the playback history list

Older Sony players (the BDP-S470 manual lists them) have *Gracenote Settings* (Auto or Manual) that download disc information, and a *Playback History List* in the options menu.
The player's action list also has `getHistoryList`, which returned an empty list for every content class on the UBP-X700, even right after a DVD played.

The idea was that the history might carry disc titles once Gracenote information had been downloaded. It is not being pursued: Sony has reportedly shut the Gracenote service down (the project owner's report; not checked independently), so there is
nothing for the players to download, and the two copies of the UBP-X700 manual that could be read do not mention Gracenote or a history list at all. No integration feature depends on this.

## Ideas not yet investigated

### Push updates ("Notification")

`getSystemInformation` lists `<function name="Notification"/>` under `supportFunction` on both the UBP-X700 and BDP-S3700. I
do not know what it does. It may mean the player can push changes (disc inserted, playback started) to a paired app, which
would let the integration stop polling and react at once. That would also be gentler on the player's fragile network stack.

What is known:

- The player's `actionList` (`register`, `getText`, `sendText`, `getContentInformation`, `getSystemInformation`,
  `getRemoteCommandList`, `getStatus`, `getHistoryList`) has no subscribe or notify action.
- The protocol notes this project started from do not mention it either.
- The player has crashed its network stack under unusual requests before, so any experiment needs care.

Results of the `notify` test on a UBP-X700 (disc playing, paused, stopped):

- The player accepts UPnP event subscriptions on AVTransport, RenderingControl and ConnectionManager (DIAL returns 501), but the
  events do not follow disc or app playback. `TransportState` stays `NO_MEDIA_PRESENT` throughout, because AVTransport only tracks
  DLNA network media. Only `CurrentTransportActions` changed ("Stop" when playback started, empty on pause), and Play and Stop sent
  no event, so it is too unreliable to use.
- No `getStatus` variant (`timeout`, `longPolling`, `notify`, `wait`, `event`) waits for a change. All answered at once.
- None of 13 guessed endpoint names (`/notification`, `/subscribe`, `/events`, `/poll` and similar) exist. All returned 404.
- `GetVolume` and `GetMute` return a UPnP error, and the event shows a fixed volume 0 and mute on, so there is no volume control.
- `getHistoryList` only answers (200) with `?class=video`, which returned an empty list after a DVD played. The other forms return 400.
- `getText` and `sendText` returned 503 while an app's own keyboard (Prime Video) was open. This probably means no player-owned
  text box was open, so text entry is not ruled out. POST forms of `sendText` returned 404, so a GET with `?text=` is the likely shape.
Results of the `playback` test on a UBP-X700 with a DVD (home, playing, paused, chapter skip, stopped):

- `getStatus` and `getContentInformation` carry no position, duration, chapter or title. They only give the class, source, disc type and
  media format. The answer is identical while playing and paused, so those states cannot be told apart. Pressing Stop on the
  remote goes straight to Home (there is no stopped-inside-the-disc state), which is the only change: the `viewing` block
  disappears and DIAL reports `stopped`.
- `getHistoryList` returned an empty list for every class tried (video, audio, music, photo, image, app, game and others), all with
  HTTP 200. The class value is accepted loosely, and the list was empty after a DVD played, so disc playback is not recorded.
- The text entry and information page parts did not run. Opening *Network Settings > Wireless* made the player drop off the network,
  so every request timed out. Both are still untested.

Results of the `deeplink` test on a UBP-X700 (DIAL app launch with a payload in the POST body):

- **YouTube** (`com.sony.iptv.type.ytleanback`) accepts a payload. `v=<video id>` opened that specific video, both as `text/plain` and as
  `application/x-www-form-urlencoded` (`v=<id>&t=0`). Sending a full `https://www.youtube.com/watch?v=...` URL, or nothing, only opened the
  app's home screen, so a URL has to be turned into the bare video id first. The launch answers HTTP 201 with a `Location` header either way,
  so the response does not say whether the payload was used.
- **YouTube start time and playlists** (second `deeplink` run, tool version 15):
  - `v=<id>&t=10` started the video partway in (about halfway through a 19-second clip), so `t=<seconds>` works.
  - `list=<playlist id>` alone opened the playlist at its first entry and queued the rest ("Up next" showed entry 2). It works the same as `text/plain` and form-encoded.
  - `list=<id>&index=3` started on a different entry than entry 1, with the following entry queued, so `index` selects the starting entry.
  - `v=<id>&list=<id>` plays that video first, then continues into the playlist. With `v` present, `index=2` did not change which video played.
  - `list=<id>&t=10` started at 0, so `t` is ignored unless a `v` is given.
  - A Mix (`v=<id>&list=RD<id>`) played the video with nothing queued, so auto-generated Mixes are not built from the id.
- Prime Video and Netflix were skipped in this run (no title code given, and Netflix was not signed in).
- **Netflix** (`com.sony.iptv.type.NRDP`) showed its sign-in / get-started screen for both payloads tried, because the player was not signed in.
  That says nothing about whether a payload is accepted. A signed-in player is needed to test it.
- The player lists ten apps, including Amazon Prime Video (`com.sony.iptv.6010`), Spotify, Music Player and Digital Concert Hall. Three
  entries are named "This Service will be terminated on 12/31/2026". All report `allowStop="true"`.

Results of the second `playback`, `extras` and `whichapp` runs on a UBP-X700 (UHD Blu-ray, then Netflix and YouTube open):

- A UHD Blu-ray reports `type=BD`, `mediaType=BD-ROM`, `mediaFormat=UHD` and nothing more. There is no audio codec, HDR, Dolby Vision, frame rate,
  chapter or position field, in `getStatus` or `getContentInformation`, while playing, paused, after a chapter skip or stopped.
- 39 read-only page names were tried on the control port (versions, network, settings, HDMI, audio, video, playback, content lists, and so on). All returned 404.
- With Netflix or YouTube open, `getStatus` has **no** `viewing` block (it only shows the disc in the tray) and `com.sony.videoplayer` stays `stopped`.
  The only sign of an open app is its own DIAL state (`/apps/<id>` is `running`). So apps are invisible to `getStatus`, and the integration's
  the *Activity* sensor and the media player's `playing` state were only true (before app detection was added) for discs and the built-in video player.
- The integration therefore finds open apps with a periodic DIAL scan (see the troubleshooting page). Reading the DIAL state of every app takes about ten requests. One of them (Spotify, right after Netflix was launched) timed out at 4 seconds.

- Conclusion: polling stays the way to read the player. Position and duration, the history list and text entry are still open.

Things worth trying, in the test tool, when someone is ready to investigate: extra options on `register`, a waiting or
long-poll option on `getStatus`, and what the `UNR` entries in `Ircc.xml` (`X_UNR_Version` 1.3) imply.

### Software version

No software version is reported over the network. It is not in `getSystemInformation`, the DIAL, IRCC or DLNA descriptions,
or the port 54400 headers (checked on a UBP-X700). It is only on the player's own screen
(*Settings > System > System Information*).

## UBP-X800M2 (control ports closed)

A full TCP scan (nmap, software with the player on) found only four open ports: 50201 and 50202 (the DIAL app launcher), 52323 (a UPnP/DLNA renderer that names itself UBP-X800M2) and 54400 (an http media client).
The other 65,531 ports, including 50001, 50002, 50004 and 10000, answer with a reset, so nothing listens there. The player cannot be paired.
Limited mode (apps, YouTube and Wake-on-LAN) works on it, confirmed by a user.

The DLNA renderer on 52323 only exposes controls for streamed (DLNA) media, not for the disc or built-in apps, so it does not replace the control ports.
