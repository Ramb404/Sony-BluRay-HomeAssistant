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
HTTP server that answers every request we tried (GET, HEAD, OPTIONS, POST, UPnP SUBSCRIBE, and a ten-path probe) with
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
- **Fragility:** heavy polling, or overlapping wake/power commands, made the player's network stack unresponsive until it
  was rebooted. This is why all requests are serialised, polling is slow by default and power commands are guarded.

## How the integration uses this

- One request at a time (a lock in the client).
- Power off is only sent when the player is up; power on only sends Wake-on-LAN (with a short cooldown).
- Poll interval depends on whether the player is on or off, and speeds up to 5 s for about a minute after a power command.

All of this comes from manual testing on one player. Other models may differ.
