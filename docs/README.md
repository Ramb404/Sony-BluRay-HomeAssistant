# Documentation

Documentation for the Sony UBP / BDP-CE Blu-ray Player integration (see the
[changelog](../CHANGELOG.md)).

**Works on:** Sony UBP-X700 and BDP-S3700 (both tested) BDP-S6700 (reported working by a user), and BDP-S1700 (limited mode only, since it has no control ports). **Not currently supported:** BDP-S470.

| Page | What is in it |
| --- | --- |
| [Setup](setup.md) | Installing, pairing, power on/off, auto discovery |
| [Automations](automations.md) | Device triggers (disc inserted, content started, ...) and examples |
| [Remote commands](remote-commands.md) | Every button you can send with `remote.send_command` |
| [Polling](polling.md) | The on and off polling intervals and their recommended minimums |
| [Troubleshooting](troubleshooting.md) | Known limits, the Quick Start setting, common problems, diagnostics |
| [Protocol notes](protocol.md) | What was observed on a BDP-S3700 and UBP-X700 and how the integration uses it |
| [Testing and development](testing.md) | The `sonytool` test program and the automated tests |
