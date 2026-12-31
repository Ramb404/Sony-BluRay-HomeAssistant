"""Constants for the Sony UBP / BDP-CE Blu-ray integration."""

from __future__ import annotations

DOMAIN = "sony_ubp"

CONF_CLIENT_ID = "client_id"
CONF_PIN = "pin"
CONF_MAC = "mac"
CONF_MODEL = "model"
CONF_GENERATION = "generation"
CONF_SKIPPED = "skipped_pairing"  # limited mode chosen on purpose although the player could be paired
CONF_LIMITED = "limited"  # set up without pairing: only the app launcher (DIAL) is used
CONF_SCAN_INTERVAL = "scan_interval"  # legacy single option, read as the "on" interval
CONF_SCAN_INTERVAL_ON = "scan_interval_on"
CONF_SCAN_INTERVAL_OFF = "scan_interval_off"
CONF_AUTO_DISCOVERY = "auto_discovery"
CONF_APP_SCAN_INTERVAL = "app_scan_interval"  # seconds between looks for an open app, 0 = never
CONF_SHOW_DIAGNOSTICS = "show_diagnostic_sensors"  # add the raw CERS and DIAL sensors
CONF_QUICK_START = "quick_start"  # the user has Quick Start enabled on the player

# Seconds between polls while the player is on / off. The minimums are only
# recommendations (a warning is logged below them), never enforced.
DEFAULT_SCAN_INTERVAL_ON = 10
DEFAULT_SCAN_INTERVAL_OFF = 30
RECOMMENDED_MIN_INTERVAL_ON = 5
RECOMMENDED_MIN_INTERVAL_OFF = 10
DEFAULT_NAME = "Sony Blu-ray Player"
CLIENT_NAME = "Home Assistant"

IRCC_SSDP_ST = "urn:schemas-sony-com:service:IRCC:1"

PORT_IRCC = 50001
PORT_CERS = 50002
PORT_DIAL = 50202
PORT_DMR = 52323

VIDEO_APP_ID = "com.sony.videoplayer"
VIDEO_APP_NAME = "Video Player"

# After a power command, poll faster for this long so the UI follows boot/shutdown.
BOOST_SECONDS = 90
BOOST_INTERVAL = 5
MISSES_BEFORE_OFF = 2  # unanswered polls in a row before a player that was on is shown as off
EXPECT_OFF_SECONDS = 60  # after a Power press from here, the first unanswered poll counts
# Ignore repeated "turn on" requests inside this window (overlapping wake/power
# commands made the player bounce during testing).
WAKE_COOLDOWN = 60

# Confirmed against a UBP-X700; the player's own command table matched this list.
# Buttons some players report that the integration does not give a built-in name or code. They are
# still accepted by name (the player's own code is used), but they raise no "unknown commands" notice:
# reported by a BDP-S3100 owner, they belong to features that are discontinued or of little use.
KNOWN_PLAYER_ONLY_COMMANDS: dict[str, str] = {
    "BrowserBack": "web browser: back (the browser and its streaming services are discontinued)",
    "BrowserForward": "web browser: forward",
    "BrowserBookmarkList": "web browser: bookmarks",
    "PartyOn": "start Party Streaming (play the same music in several rooms)",
    "PartyOff": "stop Party Streaming",
    "SEN": "Sony Entertainment Network (discontinued)",
    "ZoomIn": "zoom in (probably for browser content; not checked)",
    "ZoomOut": "zoom out (probably for browser content; not checked)",
}
KNOWN_PLAYER_ONLY_FOLDED = {name.casefold() for name in KNOWN_PLAYER_ONLY_COMMANDS}

IRCC_CODES: dict[str, str] = {
    "Confirm": "AAAAAwAAHFoAAAA9Aw==",
    "Up": "AAAAAwAAHFoAAAA5Aw==",
    "Down": "AAAAAwAAHFoAAAA6Aw==",
    "Right": "AAAAAwAAHFoAAAA8Aw==",
    "Left": "AAAAAwAAHFoAAAA7Aw==",
    "Home": "AAAAAwAAHFoAAABCAw==",
    "Options": "AAAAAwAAHFoAAAA/Aw==",
    "Return": "AAAAAwAAHFoAAABDAw==",
    "Num1": "AAAAAwAAHFoAAAAAAw==",
    "Num2": "AAAAAwAAHFoAAAABAw==",
    "Num3": "AAAAAwAAHFoAAAACAw==",
    "Num4": "AAAAAwAAHFoAAAADAw==",
    "Num5": "AAAAAwAAHFoAAAAEAw==",
    "Num6": "AAAAAwAAHFoAAAAFAw==",
    "Num7": "AAAAAwAAHFoAAAAGAw==",
    "Num8": "AAAAAwAAHFoAAAAHAw==",
    "Num9": "AAAAAwAAHFoAAAAIAw==",
    "Num0": "AAAAAwAAHFoAAAAJAw==",
    "Power": "AAAAAwAAHFoAAAAVAw==",
    "Display": "AAAAAwAAHFoAAABBAw==",
    "Audio": "AAAAAwAAHFoAAABkAw==",
    "SubTitle": "AAAAAwAAHFoAAABjAw==",
    "Favorites": "AAAAAwAAHFoAAABeAw==",
    "Yellow": "AAAAAwAAHFoAAABpAw==",
    "Blue": "AAAAAwAAHFoAAABmAw==",
    "Red": "AAAAAwAAHFoAAABnAw==",
    "Green": "AAAAAwAAHFoAAABoAw==",
    "Play": "AAAAAwAAHFoAAAAaAw==",
    "Stop": "AAAAAwAAHFoAAAAYAw==",
    "Pause": "AAAAAwAAHFoAAAAZAw==",
    "Rewind": "AAAAAwAAHFoAAAAbAw==",
    "Forward": "AAAAAwAAHFoAAAAcAw==",
    "Prev": "AAAAAwAAHFoAAABXAw==",
    "Next": "AAAAAwAAHFoAAABWAw==",
    "Replay": "AAAAAwAAHFoAAAB2Aw==",
    "Advance": "AAAAAwAAHFoAAAB1Aw==",
    "Angle": "AAAAAwAAHFoAAABlAw==",
    "TopMenu": "AAAAAwAAHFoAAAAsAw==",
    "PopUpMenu": "AAAAAwAAHFoAAAApAw==",
    "Eject": "AAAAAwAAHFoAAAAWAw==",
    "Karaoke": "AAAAAwAAHFoAAABKAw==",
    "Netflix": "AAAAAwAAHFoAAABLAw==",
    "Mode3D": "AAAAAwAAHFoAAABNAw==",
}

# Playback and navigation are sent even if the player does not list them. Every other built-in button
# is sent only when the player's own command list has it.
ALWAYS_SENT_COMMANDS = (
    "Up", "Down", "Left", "Right", "Confirm", "Return", "Home", "Options", "TopMenu", "PopUpMenu", "Display",
    "Play", "Pause", "Stop", "Rewind", "Forward", "Prev", "Next", "Replay", "Advance", "Eject",
)
ALWAYS_SENT_FOLDED = {name.casefold() for name in ALWAYS_SENT_COMMANDS}

# Option: built-in button names the owner wants sent even though the player does not list them.
CONF_ALWAYS_SEND = "always_send_commands"

# Player events (for device triggers): fired on the Home Assistant bus as EVENT_PLAYER.
EVENT_PLAYER = f"{DOMAIN}_event"
EVENT_POWER_ON = "power_on"
EVENT_POWER_OFF = "power_off"
EVENT_DISC_INSERTED = "disc_inserted"
EVENT_DISC_REMOVED = "disc_removed"
EVENT_CONTENT_STARTED = "content_started"
EVENT_CONTENT_STOPPED = "content_stopped"
EVENT_TYPES = [
    EVENT_POWER_ON,
    EVENT_POWER_OFF,
    EVENT_DISC_INSERTED,
    EVENT_DISC_REMOVED,
    EVENT_CONTENT_STARTED,
    EVENT_CONTENT_STOPPED,
]

# The player's YouTube app (DIAL). A launch with "v=<video id>" in the body opens that video.
YOUTUBE_APP_ID = "com.sony.iptv.type.ytleanback"
YOUTUBE_APP_NAME = "YouTube"

# Looking for an open app (Netflix, YouTube ...) means asking the player about each app, so it is done sparingly.
DEFAULT_APP_SCAN_INTERVAL = 60
APP_SCAN_GAP = 0.25  # seconds between the requests of one scan
