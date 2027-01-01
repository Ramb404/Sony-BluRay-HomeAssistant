# Remote commands

[Documentation index](README.md) · [Project README](../README.md)


Use these names with `remote.send_command` (case-insensitive). Raw base64 IRCC codes are also accepted.

**Which buttons exist depends on your player.** Playback and navigation buttons are always sent. Every other button is sent only if your player lists it. Your player may also have buttons beyond the [list below](#commands). See [List commands your player supports](#list-commands-your-player-supports) to find out what yours reports.

```yaml
action: remote.send_command
target:
  entity_id: remote.ubp_x700_remote
data:
  command: [Down, Down, Confirm]
  delay_secs: 0.4
```

## Repeat and delay

Two optional settings control how the presses are sent:

| Setting | What it does | Default |
| --- | --- | --- |
| `num_repeats` | Sends each command this many times, one command at a time. `[Down, Confirm]` with `num_repeats: 2` sends Down, Down, Confirm, Confirm. | 1 |
| `delay_secs` | The pause between presses, in seconds. There is no pause after the last press. | 0.4 |

```yaml
action: remote.send_command
target:
  entity_id: remote.ubp_x700_remote
data:
  command: [Down]
  num_repeats: 5
  delay_secs: 0.5
```

That moves down five items, half a second apart. Both settings were tested on a UBP-X700. A very small delay (or `0`) can drop presses
when a menu is slow to respond, so raise it if presses go missing.

## Play a YouTube video or playlist

`PlayYouTube:<video, playlist or link>` opens a specific YouTube video or playlist on the player. It goes in the same `command` list as the buttons, so
it can follow other presses, and it is run in order.

```yaml
action: remote.send_command
target:
  entity_id: remote.ubp_x700_remote
data:
  command: ["PlayYouTube:jNQXAC9IVRw"]
```

What you can give it:

| Input | Result |
| --- | --- |
| `jNQXAC9IVRw` (the 11 characters after `v=`) | That video. |
| `PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI` (a playlist id, usually starting `PL`) | The playlist from its first entry, with the rest queued. |
| `https://www.youtube.com/playlist?list=...&index=3` | The playlist starting at that entry. |
| `https://www.youtube.com/watch?v=...&list=...` | That video, then it carries on through the playlist. |
| `https://youtu.be/...?t=90` or `&t=1m30s` | That video starting 90 seconds in. |

Video links (`watch`, `youtu.be`, `shorts`, `embed`, `live`) all work; the integration pulls the pieces out of the link, because the player itself ignores a full link.
The same thing works from the media player: `media_player.play_media` with `media_content_type: youtube` and the video, playlist or link as `media_content_id`.

- The player must be on. If YouTube is already open, it is restarted with the new video.
- The player does not say whether it opened, only that the app started. A wrong or private id shows YouTube's own error on the TV.
- A start time only works on a video, and an entry number only works on a playlist without a video, so the other is left out when both are given.
- YouTube Mixes (list ids starting `RD`) are not supported: the video plays on its own.
- Only YouTube is supported. Other apps (Netflix, Prime Video) are launched from the media player's source list, without a title.
- Tested on a UBP-X700. See [protocol notes](protocol.md).

## Commands

### Always sent

Sent whether or not your player lists them, so one your player does not have will simply do nothing.

| Group | Commands |
| --- | --- |
| Navigation | `Up`, `Down`, `Left`, `Right`, `Confirm`, `Return`, `Home`, `Options`, `TopMenu`, `PopUpMenu`, `Display` |
| Playback | `Play`, `Pause`, `Stop`, `Rewind`, `Forward`, `Prev`, `Next`, `Replay`, `Advance`, `Eject` |

### Sent only if your player lists them

If your player does not list one, the action fails with an error and nothing in that call is sent.

To send one anyway, open the player's options, expand *Advanced* and type its name under *Buttons to send even if not listed* (several are separated by commas, for example `Num1, Netflix`). Only names in the two tables here can be added; a raw base64 code needs no adding.

| Group | Commands |
| --- | --- |
| Numbers | `Num0`, `Num1`, `Num2`, `Num3`, `Num4`, `Num5`, `Num6`, `Num7`, `Num8`, `Num9` |
| Color keys | `Red`, `Green`, `Yellow`, `Blue` |
| Audio / video | `Audio`, `SubTitle`, `Angle`, `Mode3D`, `Karaoke` |
| Other | `Netflix`, `Favorites`, `Power` |

These are the 43 commands known so far. The UBP-X700 and BDP-S3700 each report exactly this list with identical codes, and every button has been tested on a UBP-X700. `Power` is a toggle; prefer the media player's turn on / turn off.

Two cases are different for the second table:

- The media player's *turn off* sends `Power` either way.
- If the integration has no command list from the player (not read yet, or the player would not give one), every name in the table is sent.

Raw base64 codes are not checked against the list. Other models can have fewer or more buttons.

## Commands only your player has

Players can report buttons that are not in the table above. They are accepted by name like any other, using the player's own code, but they are known, so they raise no notice:

| Command | What it is for |
| --- | --- |
| `BrowserBack`, `BrowserForward`, `BrowserBookmarkList` | The player's web browser, which belongs to streaming services Sony has discontinued on this generation. |
| `PartyOn`, `PartyOff` | Party Streaming: playing the same music in several rooms. |
| `SEN` | Sony Entertainment Network, discontinued. |
| `ZoomIn`, `ZoomOut` | Probably for browser content. Not checked. |

None of these has been tested here, and they may do nothing on newer players.

## List commands your player supports

If your player lists other remote commands that are in neither table, the integration adds them automatically when it reads the player's own command list (at start, or the first time the player is seen on). They work with `remote.send_command` by the name the player gives them, in any capitalisation, using the player's own code. To see everything your player reports, open the player's options, expand *Advanced*, tick *List the player's remote commands* and submit (the player must be on). The notice under *Settings > Repairs* also names them. Please report them with the notice's link.
