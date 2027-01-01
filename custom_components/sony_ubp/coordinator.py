"""Polling coordinator and command helpers for the Sony UBP / BDP-CE integration."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_DEVICE_ID, CONF_TYPE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .client import (
    InvalidVideoError,
    SonyBdpAuthError,
    SonyBdpClient,
    SonyBdpConnectionError,
    SonyBdpError,
    SonyBdpRefusedError,
    UnknownCommandError,
    async_send_magic_packet,
    format_disc,
    parse_youtube_command,
    resolve_ircc,
)
from .const import (
    ALWAYS_SENT_FOLDED,
    BOOST_INTERVAL,
    APP_SCAN_GAP,
    BOOST_SECONDS,
    CONF_ALWAYS_SEND,
    CONF_APP_SCAN_INTERVAL,
    CONF_LIMITED,
    CONF_MAC,
    CONF_QUICK_START,
    CONF_SCAN_INTERVAL,
    CONF_SCAN_INTERVAL_OFF,
    CONF_SCAN_INTERVAL_ON,
    DEFAULT_APP_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL_OFF,
    DEFAULT_SCAN_INTERVAL_ON,
    DOMAIN,
    EVENT_CONTENT_STARTED,
    EVENT_PLAYER,
    EXPECT_OFF_SECONDS,
    IRCC_CODES,
    MISSES_BEFORE_OFF,
    RECOMMENDED_MIN_INTERVAL_OFF,
    RECOMMENDED_MIN_INTERVAL_ON,
    VIDEO_APP_ID,
    WAKE_COOLDOWN,
    YOUTUBE_APP_ID,
    YOUTUBE_APP_NAME,
)
from .player_events import transitions

_LOGGER = logging.getLogger(__name__)

@dataclass(frozen=True)
class SonyBdpData:
    """One poll's worth of player state."""

    ready: bool
    viewing: bool = False
    disc: dict[str, str] | None = None
    dial_running: bool = False
    # Display name of an open app (Netflix, YouTube ...), found by asking DIAL about each app. See _detect_app.
    app: str | None = None
    # False only with Quick Start enabled: the player does not answer at all, so it is
    # unplugged or off the network rather than in standby.
    reachable: bool = True

    @property
    def content_active(self) -> bool:
        """A disc or an app is up (menu, playing or paused - the player cannot say which)."""
        return self.ready and (self.viewing or self.dial_running or self.app is not None)

    @property
    def disc_format(self) -> str | None:
        return format_disc(self.disc)


class SonyBdpCoordinator(DataUpdateCoordinator[SonyBdpData]):
    """Polls the player gently and wraps the guarded power/IRCC commands."""

    config_entry: SonyBdpConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: SonyBdpConfigEntry, client: SonyBdpClient
    ) -> None:
        options = entry.options
        on_seconds = float(
            options.get(
                CONF_SCAN_INTERVAL_ON,
                options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_ON),
            )
        )
        off_seconds = float(
            options.get(CONF_SCAN_INTERVAL_OFF, DEFAULT_SCAN_INTERVAL_OFF)
        )
        if on_seconds < RECOMMENDED_MIN_INTERVAL_ON:
            _LOGGER.warning(
                "Polling every %ss while on is below the recommended %ss; "
                "the player may become unresponsive",
                on_seconds,
                RECOMMENDED_MIN_INTERVAL_ON,
            )
        if off_seconds < RECOMMENDED_MIN_INTERVAL_OFF:
            _LOGGER.warning(
                "Polling every %ss while off is below the recommended %ss; "
                "the player may become unresponsive",
                off_seconds,
                RECOMMENDED_MIN_INTERVAL_OFF,
            )
        self._interval_on = timedelta(seconds=on_seconds)
        self._interval_off = timedelta(seconds=off_seconds)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=self._interval_on,
        )
        self.client = client
        # Set up without pairing: only the app launcher is used (see _poll_limited).
        self.limited: bool = bool(entry.data.get(CONF_LIMITED, False))
        self.quick_start: bool = bool(options.get(CONF_QUICK_START, False))
        self.app_scan_interval: float = float(
            options.get(CONF_APP_SCAN_INTERVAL, DEFAULT_APP_SCAN_INTERVAL)
        )
        self._running_app: str | None = None
        # Nothing answered the ping made before the first poll.
        self.offline_at_startup = False
        self._last_app_scan: float | None = None
        # The first app scan was left out of the startup poll and still has to run.
        self.first_scan_pending = False
        # Kept only for the diagnostics download: what the last failed poll looked like.
        self.last_failure: dict[str, str] | None = None
        self.last_success: str | None = None
        self.mac: str | None = entry.data.get(CONF_MAC)
        self.apps: dict[str, str] = {}
        # Commands the player itself lists that the built-in table lacks: {lower-case name: its own code}.
        self.extra_commands: dict[str, str] = {}
        self.commands_scanned = False
        self.player_commands: dict[str, str] = {}  # everything the player listed, {name: code}
        # Buttons the owner added in the options: sent whether or not the player lists them.
        self.always_send = {name.casefold() for name in options.get(CONF_ALWAYS_SEND, [])}
        self.command_scan: Callable[[], Awaitable[Any]] | None = None
        self._was_ready = False
        self._boost_until = 0.0
        self._last_wake: float | None = None
        self._misses = 0  # polls in a row the player did not answer
        self._off_expected_until = 0.0

    # ------------------------------------------------------------------ polling

    def boost(self, seconds: float = BOOST_SECONDS) -> None:
        """Poll faster for a while (after a power command)."""
        self._boost_until = time.monotonic() + seconds
        self._tune()

    def _tune(self, ready: bool | None = None) -> None:
        """Pick the poll interval: boosted, else the on or off interval."""
        if ready is None:
            ready = self.data is None or self.data.ready
        if time.monotonic() < self._boost_until:
            self.update_interval = timedelta(seconds=BOOST_INTERVAL)
        else:
            self.update_interval = self._interval_on if ready else self._interval_off

    def _hold(self, definite: bool = False) -> bool:
        """Count an unanswered poll. True: keep showing the player as on until the next one confirms it.

        A busy player can miss a single request. No waiting when the answer is definite (the connection
        was refused, as in standby) or when Power was just pressed from here.
        """
        self._misses += 1
        return (
            not definite
            and self.data is not None
            and self.data.ready
            and self._misses < MISSES_BEFORE_OFF
            and time.monotonic() >= self._off_expected_until
        )

    async def _async_update_data(self) -> SonyBdpData:
        # The first poll after a deferred startup scan finds apps that were already open.
        catching_up = self.first_scan_pending and self.data is not None
        data = await self._poll()
        if catching_up and data is not self.data:  # a held poll did not look for apps
            self.first_scan_pending = False
        self._tune(data.ready)
        if (
            data.ready
            and not self._was_ready
            and not self.commands_scanned
            and not self.limited
            and self.command_scan is not None
        ):
            # The player was off when the integration started: learn its command list now.
            self.config_entry.async_create_background_task(
                self.hass, self.command_scan(), "sony_ubp command scan"
            )
        self._was_ready = data.ready
        if self.data is not None:
            # An app that was open before Home Assistant looked has not just been started.
            quiet = (EVENT_CONTENT_STARTED,) if catching_up and data.app is not None else ()
            self._fire_events(self.data, data, quiet)
        return data

    def _fire_events(
        self, old: SonyBdpData, new: SonyBdpData, quiet: tuple[str, ...] = ()
    ) -> None:
        """Fire bus events for what changed since the last poll (used by device triggers)."""
        changes = [c for c in transitions(old, new) if c[0] not in quiet]
        if not changes:
            return
        registry = dr.async_get(self.hass)
        identifier = (DOMAIN, self.config_entry.unique_id)
        # async_get_device stops working in Home Assistant 2027.8; older versions have only that.
        if hasattr(registry, "async_get_device_by_identifier"):
            device = registry.async_get_device_by_identifier(identifier, self.config_entry.entry_id)
        else:
            device = registry.async_get_device(identifiers={identifier})
        if device is None:
            return
        for event_type, extra in changes:
            self.hass.bus.async_fire(
                EVENT_PLAYER, {CONF_DEVICE_ID: device.id, CONF_TYPE: event_type, **extra}
            )

    async def _poll_limited(self) -> SonyBdpData:
        """Limited mode: the player's control ports are not usable, so only the app launcher (DIAL) is asked.

        It says whether the built-in video player or an app is open. It cannot tell "on" from "in network
        standby", so a player that answers is treated as on.
        """
        dial = await self.client.dial_state()
        if dial is None:
            self.last_failure = {
                "time": dt_util.utcnow().isoformat(timespec="seconds"),
                "kind": "no_answer_or_other",
                "error": "The app launcher did not answer",
            }
            if self._hold():
                return self.data
            self._running_app = None
            return SonyBdpData(ready=False)
        self._misses = 0
        self.last_success = dt_util.utcnow().isoformat(timespec="seconds")
        if not self.apps:
            try:
                self.apps = await self.client.list_apps()
            except SonyBdpError as err:
                _LOGGER.debug("Could not load the app list yet: %s", err)
        app = await self._detect_app(False, dial == "running")
        return SonyBdpData(ready=True, dial_running=dial == "running", app=app)

    async def _poll(self) -> SonyBdpData:
        # At startup only: do not wait on request timeouts for a player that is not there.
        # Every later poll asks as usual, so a slow player is picked up on the next one.
        if self.data is None and not await self.client.ping(limited=self.limited):
            self.offline_at_startup = True
            self.last_failure = {
                "time": dt_util.utcnow().isoformat(timespec="seconds"),
                "kind": "no_answer_or_other",
                "error": "No answer to the startup ping",
            }
            # As after a timed out poll: with Quick Start, silence means unreachable.
            return SonyBdpData(ready=False, reachable=self.limited or not self.quick_start)
        if self.limited:
            return await self._poll_limited()
        try:
            status = await self.client.get_status()
        except SonyBdpAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="pairing_lost"
            ) from err
        except SonyBdpConnectionError as err:
            # Off, asleep or still booting: a normal state, not an error.
            self.last_failure = {
                "time": dt_util.utcnow().isoformat(timespec="seconds"),
                "kind": "refused" if isinstance(err, SonyBdpRefusedError) else "no_answer_or_other",
                "error": f"{type(err).__name__}: {str(err).replace(self.client.host, 'player')}",
            }
            if self._hold(definite=isinstance(err, SonyBdpRefusedError)):
                return self.data
            self._running_app = None
            if self.quick_start and not await self._standby_answers(err):
                return SonyBdpData(ready=False, reachable=False)
            return SonyBdpData(ready=False)

        self._misses = 0
        self.last_success = dt_util.utcnow().isoformat(timespec="seconds")
        dial = await self.client.dial_state()
        if not self.apps:
            try:
                self.apps = await self.client.list_apps()
            except SonyBdpError as err:
                _LOGGER.debug("Could not load the app list yet: %s", err)
        app = await self._detect_app(status["viewing"], dial == "running")
        return SonyBdpData(
            ready=True,
            viewing=status["viewing"],
            disc=status["disc"],
            dial_running=dial == "running",
            app=app,
        )

    async def _detect_app(self, viewing: bool, video_player_running: bool) -> str | None:
        """The open app's name, or None.

        The player does not say which app is open; the only sign is each app's own DIAL state, which
        costs one request per app (about ten). So this is gentle:
        - nothing is asked while a disc or the video player is up, or when the option is 0;
        - while no app is known, every app is checked once per app_scan_interval;
        - once an app is found, only that app is checked on each normal poll, until it closes.
        """
        if self.app_scan_interval <= 0 or not self.apps:
            return None
        if viewing or video_player_running:
            self._running_app = None
            return None
        if self._running_app is not None:
            app_id = self.apps.get(self._running_app)
            if app_id and await self.client.dial_state(app_id) == "running":
                return self._running_app
            self._running_app = None
            self._last_app_scan = time.monotonic()
            return None
        if self.data is None:
            # Startup: do not hold up setup with a request per app; scan right after it.
            self.first_scan_pending = True
            return None
        now = time.monotonic()
        if self._last_app_scan is not None and now - self._last_app_scan < self.app_scan_interval:
            return None
        self._last_app_scan = now
        for name, app_id in sorted(self.apps.items()):
            if app_id == VIDEO_APP_ID:
                continue
            if await self.client.dial_state(app_id) == "running":
                self._running_app = name
                return name
            await asyncio.sleep(APP_SCAN_GAP)
        return None

    async def _standby_answers(self, err: SonyBdpConnectionError) -> bool:
        """With Quick Start on, a player in standby still answers on the network.

        Seen on a UBP-X700: in standby the control ports refuse the connection straight away
        and the app launcher (DIAL) still replies. An unplugged player answers nothing, so every
        request times out.
        """
        if isinstance(err, SonyBdpRefusedError):
            return True
        return await self.client.dial_state() is not None

    # ----------------------------------------------------------------- commands

    def require_ready(self) -> None:
        if self.data is not None and not self.data.ready:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="player_off"
            )

    def _not_reported(self, command: str) -> bool:
        """A built-in button that needs the player to list it, and the player's list does not.

        With no list to go by (not read yet, or the player would not give one) nothing is held back.
        Raw IRCC codes are not names, so they are sent as given.
        """
        name = command.strip().casefold()
        if not self.player_commands or name in ALWAYS_SENT_FOLDED | self.always_send:
            return False
        if name not in {known.casefold() for known in IRCC_CODES}:
            return False
        return name not in {listed.casefold() for listed in self.player_commands}

    async def async_send(self, *commands: str, delay: float = 0.4, turning_off: bool = False) -> None:
        """Press remote buttons and run "PlayYouTube:<id>" commands in order, validated up front.

        turning_off: the media player's own turn off, which sends Power whether or not it is listed.
        """
        steps: list[tuple[str, str | None]] = []  # (command, YouTube payload or None for a button)
        try:
            for command in commands:
                payload = parse_youtube_command(command)
                if payload is None and command.strip().casefold() not in self.extra_commands:
                    resolve_ircc(command)
                steps.append((command, payload))
        except UnknownCommandError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="unknown_command", translation_placeholders={"command": str(err)}
            ) from err
        except InvalidVideoError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_video", translation_placeholders={"value": str(err)}
            ) from err
        if self.limited and any(payload is None for _, payload in steps):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="limited_buttons"
            )
        self.require_ready()
        if not turning_off:
            for command, payload in steps:
                if payload is None and self._not_reported(command):
                    raise ServiceValidationError(
                        translation_domain=DOMAIN,
                        translation_key="unreported_command",
                        translation_placeholders={"command": command},
                    )
        for index, (command, payload) in enumerate(steps):
            try:
                if payload is None:
                    # The player's own code for a command we had no name for, else our table.
                    code = self.extra_commands.get(command.strip().casefold(), command)
                    await self.client.send_ircc(code)
                    if resolve_ircc(code) == IRCC_CODES["Power"]:
                        self._off_expected_until = time.monotonic() + EXPECT_OFF_SECONDS
                else:
                    await self.client.launch_app(
                        self.apps.get(YOUTUBE_APP_NAME, YOUTUBE_APP_ID), payload
                    )
            except SonyBdpAuthError as err:
                self.config_entry.async_start_reauth(self.hass)
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="pairing_lost"
                ) from err
            except SonyBdpError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="send_failed", translation_placeholders={"command": command, "error": str(err)}
                ) from err
            if index < len(steps) - 1:
                await asyncio.sleep(delay)
        await self.async_request_refresh()

    async def async_power_on(self, force: bool = False) -> None:
        """Wake-on-LAN. Needs 'Remote Start' enabled on the player."""
        # In limited mode "ready" only means the app launcher answers, which some players keep
        # doing in standby, so a turn-on is always sent there (the cooldown below still applies).
        # A player whose last poll went unanswered may well be off, so it is woken too.
        if (
            not force
            and not self.limited
            and self.data is not None
            and self.data.ready
            and not self._misses
        ):
            return
        if not self.mac:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="no_mac"
            )
        now = time.monotonic()
        if self._last_wake is not None and now - self._last_wake < WAKE_COOLDOWN:
            _LOGGER.debug("Ignoring turn-on: a wake was sent moments ago")
            return
        self._last_wake = now
        self._off_expected_until = 0.0
        try:
            await async_send_magic_packet(self.mac, self.client.host)
        except (OSError, ValueError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="wake_failed", translation_placeholders={"error": str(err)}
            ) from err
        self.boost()
        # The next poll is already scheduled at the slow "off" interval. Poll once now, so the
        # fast interval starts here. Not awaited: turning on must not wait for a booting player.
        self.config_entry.async_create_background_task(
            self.hass, self.async_request_refresh(), "sony_ubp poll after wake"
        )

    async def async_power_off(self) -> None:
        """Send the Power toggle, but only if the player is up."""
        if self.limited:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="limited_power_off"
            )
        if self._misses and self.data is not None and self.data.ready:
            await self.async_refresh()  # the last poll went unanswered: look again before toggling
        if self.data is None or not self.data.ready:
            _LOGGER.debug("Ignoring turn-off: the player is not up")
            return
        await self.async_send("Power", turning_off=True)
        self.boost(60)

    async def async_launch_app(self, name: str) -> None:
        """Launch a DIAL app by display name (restarts it if already running)."""
        app_id = self.apps.get(name)
        if app_id is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="unknown_app", translation_placeholders={"app": name}
            )
        self.require_ready()
        try:
            await self.client.launch_app(app_id)
        except SonyBdpError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="launch_failed", translation_placeholders={"app": name, "error": str(err)}
            ) from err
        await self.async_request_refresh()


type SonyBdpConfigEntry = ConfigEntry[SonyBdpCoordinator]
