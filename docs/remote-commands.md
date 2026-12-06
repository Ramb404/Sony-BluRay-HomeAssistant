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

| Group | Commands |
| --- | --- |
| Navigation | `Up`, `Down`, `Left`, `Right`, `Confirm`, `Return`, `Home`, `Options`, `TopMenu`, `PopUpMenu`, `Display` |
| Playback | `Play`, `Pause`, `Stop`, `Rewind`, `Forward`, `Prev`, `Next`, `Replay`, `Advance`, `Eject` |
| Numbers | `Num0`, `Num1`, `Num2`, `Num3`, `Num4`, `Num5`, `Num6`, `Num7`, `Num8`, `Num9` |
| Color keys | `Red`, `Green`, `Yellow`, `Blue` |
| Audio / video | `Audio`, `SubTitle`, `Angle`, `Mode3D`, `Karaoke` |
| Other | `Netflix`, `Favorites`, `Power` |

That is all 43 commands. The player's own command list matched this table exactly, but only some of the buttons have been
pressed on real hardware (Home, Confirm, Eject, Play, Pause, Advance, Power and Top Menu). The rest are **untested**.
`Power` is a toggle; prefer the media player's turn on / turn off.
