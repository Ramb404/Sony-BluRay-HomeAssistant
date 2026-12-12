# Remote commands

[Documentation index](README.md) · [Project README](../README.md)


Use these names with `remote.send_command` (case-insensitive). Raw base64 IRCC codes are also accepted.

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

That moves down five items, half a second apart. Both settings were tested on a real UBP-X700. A very small delay (or `0`) can drop presses
when a menu is slow to respond, so raise it if presses go missing.

## Play a YouTube video

`PlayYouTube:<video id>` opens a specific YouTube video on the player. It goes in the same `command` list as the buttons, so
it can follow other presses, and it is run in order.

```yaml
action: remote.send_command
target:
  entity_id: remote.ubp_x700_remote
data:
  command: ["PlayYouTube:jNQXAC9IVRw"]
```

The video id is the 11 characters after `v=` in a YouTube link. A full link also works (`watch`, `youtu.be`, `shorts`, `embed` and `live` links),
and the integration pulls the id out of it, because the player itself ignores a full link. Notes:

- The player must be on. If YouTube is already open, it is restarted with the new video.
- The player does not say whether the video opened, only that the app started. A wrong or private video id shows YouTube's own error on the TV.
- Only YouTube is supported. Other apps (Netflix, Prime Video) are launched from the media player's source list, without a title.
- It was tested on a UBP-X700 with a bare id. See [protocol notes](protocol.md).

## Commands

| Group | Commands |
| --- | --- |
| Navigation | `Up`, `Down`, `Left`, `Right`, `Confirm`, `Return`, `Home`, `Options`, `TopMenu`, `PopUpMenu`, `Display` |
| Playback | `Play`, `Pause`, `Stop`, `Rewind`, `Forward`, `Prev`, `Next`, `Replay`, `Advance`, `Eject` |
| Numbers | `Num0`, `Num1`, `Num2`, `Num3`, `Num4`, `Num5`, `Num6`, `Num7`, `Num8`, `Num9` |
| Color keys | `Red`, `Green`, `Yellow`, `Blue` |
| Audio / video | `Audio`, `SubTitle`, `Angle`, `Mode3D`, `Karaoke` |
| Other | `Netflix`, `Favorites`, `Power` |

That is all 43 commands. The player's own command list matched this table exactly, and every button has been tested on a
real UBP-X700. A BDP-S3700 reports the same 43 commands with identical codes. `Power` is a toggle; prefer the media player's turn on / turn off.
