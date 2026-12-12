"""Remote entity: every button on the player's remote."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.components.remote import (
    ATTR_DELAY_SECS,
    ATTR_NUM_REPEATS,
    DEFAULT_DELAY_SECS,
    RemoteEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SonyBdpConfigEntry, SonyBdpCoordinator
from .entity import SonyBdpEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SonyBdpConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([SonyBdpRemote(entry.runtime_data)])


class SonyBdpRemote(SonyBdpEntity, RemoteEntity):
    """Use remote.send_command with button names such as Play, TopMenu, Num5, Netflix, or PlayYouTube:<video id>."""

    _attr_translation_key = "remote"

    def __init__(self, coordinator: SonyBdpCoordinator) -> None:
        super().__init__(coordinator, "remote")

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.ready

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_power_on()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_power_off()

    async def async_send_command(self, command: Iterable[str], **kwargs: Any) -> None:
        repeats = kwargs.get(ATTR_NUM_REPEATS, 1)
        delay = kwargs.get(ATTR_DELAY_SECS, DEFAULT_DELAY_SECS)
        commands = [cmd for cmd in command for _ in range(repeats)]
        await self.coordinator.async_send(*commands, delay=delay)
