"""Media player: power, transport buttons, app launcher (source list) and eject."""

from __future__ import annotations

from typing import Any

from homeassistant.components.media_player import (
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_platform, service
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, VIDEO_APP_NAME
from .coordinator import SonyBdpConfigEntry, SonyBdpCoordinator
from .entity import SonyBdpEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SonyBdpConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([SonyBdpMediaPlayer(entry.runtime_data)])
    # Newer versions register it in async_setup (__init__.py).
    if not hasattr(service, "async_register_platform_entity_service"):
        platform = entity_platform.async_get_current_platform()
        platform.async_register_entity_service("eject", None, "async_eject")


class SonyBdpMediaPlayer(SonyBdpEntity, MediaPlayerEntity):
    """The player.

    State is OFF when the player is unreachable, PLAYING when a disc, the built-in
    video player or an app is up (menu, playing or paused - the player cannot report which; apps are only
    found by the periodic app check, see the app_scan_interval option) and IDLE when
    it is on at its home screen.
    """

    _attr_name = None
    _attr_supported_features = (
        MediaPlayerEntityFeature.TURN_ON
        | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.PLAY
        | MediaPlayerEntityFeature.PAUSE
        | MediaPlayerEntityFeature.STOP
        | MediaPlayerEntityFeature.NEXT_TRACK
        | MediaPlayerEntityFeature.PREVIOUS_TRACK
        | MediaPlayerEntityFeature.SELECT_SOURCE
        | MediaPlayerEntityFeature.PLAY_MEDIA
    )

    def __init__(self, coordinator: SonyBdpCoordinator) -> None:
        super().__init__(coordinator, "media_player")
        if coordinator.limited:  # no remote buttons without pairing
            self._attr_supported_features = (
                MediaPlayerEntityFeature.TURN_ON
                | MediaPlayerEntityFeature.SELECT_SOURCE
                | MediaPlayerEntityFeature.PLAY_MEDIA
            )

    @property
    def state(self) -> MediaPlayerState:
        data = self.coordinator.data
        if not data.ready:
            return MediaPlayerState.OFF
        if data.content_active:
            return MediaPlayerState.PLAYING
        return MediaPlayerState.IDLE

    @property
    def media_title(self) -> str | None:
        """What is up: "Home", the open app, "Blu-ray" / "DVD" for a disc, or "Video Player"."""
        data = self.coordinator.data
        if not data.ready:
            return None
        if data.app is not None:
            return data.app
        if data.content_active:
            fmt = data.disc_format or ""
            if "BD" in fmt or "Blu" in fmt:
                return "Blu-ray"
            if "DVD" in fmt:
                return "DVD"
            return fmt if data.disc is not None else VIDEO_APP_NAME
        return "Home"

    @property
    def source(self) -> str | None:
        data = self.coordinator.data
        if not data.ready:
            return None
        if data.app is not None:
            return data.app
        return VIDEO_APP_NAME if data.dial_running else None

    @property
    def source_list(self) -> list[str] | None:
        return sorted(self.coordinator.apps) or None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        if self.coordinator.limited:
            return {"limited_mode": True, "dial_video_player_running": data.dial_running}
        return {
            "disc_present": data.disc is not None,
            "disc_format": data.disc_format,
            "cers_viewing": data.viewing,
            "dial_video_player_running": data.dial_running,
        }

    async def async_turn_on(self) -> None:
        await self.coordinator.async_power_on()

    async def async_turn_off(self) -> None:
        await self.coordinator.async_power_off()

    async def async_media_play(self) -> None:
        await self.coordinator.async_send("Play")

    async def async_media_pause(self) -> None:
        await self.coordinator.async_send("Pause")

    async def async_media_stop(self) -> None:
        await self.coordinator.async_send("Stop")

    async def async_media_next_track(self) -> None:
        await self.coordinator.async_send("Next")

    async def async_media_previous_track(self) -> None:
        await self.coordinator.async_send("Prev")

    async def async_select_source(self, source: str) -> None:
        await self.coordinator.async_launch_app(source)

    async def async_play_media(
        self, media_type: str, media_id: str, **kwargs: Any
    ) -> None:
        """Open a YouTube video or playlist: media_type "youtube", media_id a video id, playlist id or link."""
        if media_type.lower() != "youtube":
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unsupported_media_type",
                translation_placeholders={"media_type": repr(media_type)},
            )
        await self.coordinator.async_send(f"PlayYouTube:{media_id}")

    async def async_eject(self) -> None:
        """Open or close the disc tray (entity service sony_ubp.eject)."""
        await self.coordinator.async_send("Eject")
