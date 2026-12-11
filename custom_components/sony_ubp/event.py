"""Event entity: fires when the player powers on or off, a disc goes in or out, or content starts or stops."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SonyBdpConfigEntry, SonyBdpCoordinator, SonyBdpData
from .entity import SonyBdpEntity

PARALLEL_UPDATES = 0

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


def transitions(old: SonyBdpData, new: SonyBdpData) -> list[tuple[str, dict[str, str]]]:
    """Events between two polls. Nothing is reported when either poll could not reach the player."""
    if not (old.reachable and new.reachable):
        return []
    if old.ready != new.ready:
        return [(EVENT_POWER_ON if new.ready else EVENT_POWER_OFF, {})]
    if not new.ready:
        return []

    found: list[tuple[str, dict[str, str]]] = []
    if old.disc is not None and (new.disc is None or old.disc_format != new.disc_format):
        found.append((EVENT_DISC_REMOVED, {"disc_format": old.disc_format or ""}))
    if new.disc is not None and (old.disc is None or old.disc_format != new.disc_format):
        found.append((EVENT_DISC_INSERTED, {"disc_format": new.disc_format or ""}))
    if old.content_active != new.content_active:
        found.append(
            (EVENT_CONTENT_STARTED if new.content_active else EVENT_CONTENT_STOPPED, {})
        )
    return found


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SonyBdpConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([SonyBdpEventEntity(entry.runtime_data)])


class SonyBdpEventEntity(SonyBdpEntity, EventEntity):
    """One entity for all player events. Use its state or event_type in automations."""

    _attr_name = "Events"
    _attr_icon = "mdi:bell-outline"
    _attr_event_types = EVENT_TYPES

    def __init__(self, coordinator: SonyBdpCoordinator) -> None:
        super().__init__(coordinator, "events")
        self._previous: SonyBdpData | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # No events for whatever state the player was already in.
        self._previous = self.coordinator.data

    @callback
    def _handle_coordinator_update(self) -> None:
        new = self.coordinator.data
        old, self._previous = self._previous, new
        if old is not None:
            for event_type, attributes in transitions(old, new):
                self._trigger_event(event_type, attributes)
                # One write per event, so two events in one poll are both recorded.
                self.async_write_ha_state()
        super()._handle_coordinator_update()
