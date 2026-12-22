"""Event entity: the same player changes as the device triggers, listed with the device's other triggers."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.const import CONF_DEVICE_ID, CONF_TYPE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import EVENT_DISC_INSERTED, EVENT_DISC_REMOVED, EVENT_PLAYER, EVENT_TYPES
from .coordinator import SonyBdpConfigEntry, SonyBdpCoordinator
from .entity import SonyBdpEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SonyBdpConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([SonyBdpEvent(entry.runtime_data)])


class SonyBdpEvent(SonyBdpEntity, EventEntity):
    """Passes on what the coordinator puts on the bus for this player."""

    _attr_translation_key = "player"

    def __init__(self, coordinator: SonyBdpCoordinator) -> None:
        super().__init__(coordinator, "events")
        # Limited mode has no disc information.
        self._attr_event_types = [
            t
            for t in EVENT_TYPES
            if not (coordinator.limited and t in (EVENT_DISC_INSERTED, EVENT_DISC_REMOVED))
        ]

    @property
    def available(self) -> bool:
        # Always available: coming back from "unavailable" would restore the last event,
        # which automations can mistake for a new one.
        return True

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.hass.bus.async_listen(EVENT_PLAYER, self._handle_player_event))

    @callback
    def _handle_player_event(self, event: Event) -> None:
        if self.device_entry is None or event.data.get(CONF_DEVICE_ID) != self.device_entry.id:
            return
        extra = {k: v for k, v in event.data.items() if k not in (CONF_DEVICE_ID, CONF_TYPE)}
        self._trigger_event(event.data[CONF_TYPE], extra)
        self.async_write_ha_state()
