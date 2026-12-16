"""Sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SonyBdpConfigEntry, SonyBdpCoordinator, SonyBdpData
from .entity import SonyBdpEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class SonyBdpSensorDescription(SensorEntityDescription):
    value_fn: Callable[[SonyBdpData], str | None]


SENSORS: tuple[SonyBdpSensorDescription, ...] = (
    SonyBdpSensorDescription(
        key="disc_format",
        translation_key="disc_format",
        icon="mdi:disc",
        value_fn=lambda d: d.disc_format or "No disc",
    ),
    SonyBdpSensorDescription(
        key="state",
        translation_key="activity",
        icon="mdi:state-machine",
        value_fn=lambda d: (
            "off"
            if not d.ready
            else "content" if d.content_active else "home"
        ),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SonyBdpConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    # Limited mode has no disc information.
    async_add_entities(
        SonyBdpSensor(coordinator, d)
        for d in SENSORS
        if not (coordinator.limited and d.key == "disc_format")
    )


class SonyBdpSensor(SonyBdpEntity, SensorEntity):
    entity_description: SonyBdpSensorDescription

    def __init__(
        self, coordinator: SonyBdpCoordinator, description: SonyBdpSensorDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        # "Activity" always reads (including "off"); the disc sensor needs the player up.
        if self.entity_description.key == "state":
            return super().available
        return super().available and self.coordinator.data.ready

    @property
    def native_value(self) -> str | None:
        return self.entity_description.value_fn(self.coordinator.data)
