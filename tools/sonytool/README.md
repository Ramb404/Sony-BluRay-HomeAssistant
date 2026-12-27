# sonytool: test your Blu-ray player

A single program that checks a Sony Blu-ray player over your home network and saves a report. Use it to help
add support for a player model that has not been tested yet. No install, no dependencies.

## For testers (Windows)

1. Download `sonytool.exe` from this folder.
2. Turn your player **on** and wait for its Home screen. Take out any disc and close any app.
3. Double-click `sonytool.exe`. Windows may warn that it is from an unknown publisher (the program is not
   code-signed). Choose *More info*, then *Run anyway*.
4. Answer the questions. It asks for the model number, finds the player (or asks for its IP address), and asks you
   to enter the PIN the player shows on the TV when pairing.
5. Follow the prompts. Some steps ask you to press buttons on the player's own remote, start a disc, or turn the
   player off and on. The whole run takes about 5 to 10 minutes.
6. When it finishes it saves `sony-bluray-report-<date>-<model>.txt` in your **Downloads** folder.
   Send that file back (for example by attaching it to a GitHub issue).

What it does and does not do:

- It reads information from the player, and (only if you agree) presses harmless remote buttons. It never presses
  Power, Eject, Confirm or Netflix.
- It sends a Wake-on-LAN packet only in the standby test, only if you agree, and not at all if you say Remote Start or Quick Start is off.
- The MAC address is partly hidden in the report. The PIN is never written to disk or to the report.
- It only talks to the player, to this computer's network for discovery, and nothing else. It sends no data
  anywhere itself; you send the report file.
- Every step is optional if you answer `n`. If a step fails the report keeps going, and a partial report is saved
  as it goes.

What the report contains: which network ports the player has open (including port 10000, which some newer models are
reported to use), what it answers for each service, its app list, its own remote-command list compared with the one
this integration uses, status readings while idle, playing and paused, which buttons it accepts, what it answers in
standby, and how long it takes to wake with Wake-on-LAN.

## For developers

Run `sonytool.exe shell` (or `go run . shell`) for the interactive prompt. Type `help` for the commands: `discover`,
`info`, `pair`, `status`, `probe`, `cmds`, `apps`, `send`, `ports`, `paths`, `tcp`, `raw`, `lite`, `wake` and more.
`report` runs the full automatic report.

`oldplayer` (no pairing needed) is for players that answer HTTP 403 to everything, such as the BDP-S470. The full report offers it when that
happens. It reads the player's own description file and follows the addresses in it, then tries to register while naming itself in the
ways Sony's apps and other libraries for players of this age do (for example `MediaRemote:` followed by a made-up address), first at the
Home menu and then with *BD Remote Device Registration* open. If port 80 is open, the addresses some Sony devices have there are tried too. If the player asks for a PIN, type it in. A successful registration stays in the player's
list of remote devices until removed there. If everything is refused, it offers to press the Right arrow without pairing. It saves
`sony-bluray-oldplayer-<date>.txt` to Downloads.

`notify` (paired players only) is a guided test of the player's "Notification" feature: it subscribes to the player's UPnP event
feeds, asks you to press Pause, Play and Stop on the remote, tries a few `getStatus` variants that might wait for a change, and
saves `sony-bluray-notify-<date>.txt` to Downloads. It presses no buttons itself. Allow it through the Windows firewall on private
networks, because the player has to call the PC back.

`playback` (paired players only) is a second guided test. It saves the full `getStatus` and `getContentInformation` answers while a disc
plays, is paused, skips a chapter and stops, so a position or duration counter would show up. It also tries more `getHistoryList`
class values, tries typing text into a text box that belongs to the player itself (read the on-screen steps first), and checks a list
of read-only information pages. It saves `sony-bluray-playback-<date>.txt` to Downloads.

`extras` (paired players only) finishes what `playback` could not: a read-only scan of information pages (leave the player on Home), then
typing the word `sonytest` into any on-screen keyboards you open one after another (do not use Network Settings > Wireless, it takes the
player off the network). It saves `sony-bluray-extras-<date>.txt` to Downloads.

`deeplink` (no pairing needed) tests whether the app launcher accepts extra data that opens one specific YouTube video or Netflix title instead
of only the app's home screen. It starts each app a few times with different payloads and asks what appeared on the TV. Leave the player on
its Home screen first. It saves `sony-bluray-deeplink-<date>.txt` to Downloads.

`deeplink` also tries a YouTube start time and playlist, and a Prime Video title (you paste an Amazon link), and tests Netflix only if you say it is signed in.

`whichapp` (paired players only) saves the full `getStatus` and `getContentInformation` answers and the DIAL state of every app while you open
apps one after another, to see whether the player names the open app anywhere. It saves `sony-bluray-apps-<date>.txt` to Downloads.

`dlna` (no pairing needed) looks at the player's network-playback side: its services and actions, the file formats it says it can play, and a few
read-only answers. Optionally it asks the player to play a network video for about 25 seconds and prints the position and duration it reports.
It saves `sony-bluray-dlna-<date>.txt` to Downloads.

Build from this folder (Go 1.24 or newer). The first command builds the guided test that testers run. The second builds a
"manual" exe that opens the interactive prompt when double-clicked:

```
GOOS=windows GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o sonytool.exe .
GOOS=windows GOARCH=amd64 go build -trimpath -ldflags="-s -w -X main.defaultMode=shell" -o sonytool-manual.exe .
go build -o sonytool .            # Linux or macOS
```

Files: `main.go` holds the protocol commands and the interactive shell. `report.go` is the automatic report.
