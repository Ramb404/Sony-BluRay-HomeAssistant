"""Binary sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SonyBdpConfigEntry, SonyBdpCoordinator, SonyBdpData
from .entity import SonyBdpEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class SonyBdpBinarySensorDescription(BinarySensorEntityDescription):
    value_fn: Callable[[SonyBdpData], bool]
    # False = stay available (and read "off") while the player is powered down.
    needs_ready: bool = True


BINARY_SENSORS: tuple[SonyBdpBinarySensorDescription, ...] = (
    SonyBdpBinarySensorDescription(
        key="power",
        translation_key="power",
        device_class=BinarySensorDeviceClass.POWER,
        value_fn=lambda d: d.ready,
        needs_ready=False,
    ),
    SonyBdpBinarySensorDescription(
        key="content_active",
        name="Content active",
        icon="mdi:movie-open-play",
        value_fn=lambda d: d.content_active,
        needs_ready=False,
    ),
    SonyBdpBinarySensorDescription(
        key="disc_present",
        translation_key="disc_present",
        icon="mdi:disc",
        value_fn=lambda d: d.disc is not None,
    ),
    SonyBdpBinarySensorDescription(
        key="cers_viewing",
        name="CERS viewing",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: d.viewing,
    ),
    SonyBdpBinarySensorDescription(
        key="dial_running",
        name="DIAL video player running",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: d.dial_running,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SonyBdpConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        SonyBdpBinarySensor(coordinator, description) for description in BINARY_SENSORS
    )


class SonyBdpBinarySensor(SonyBdpEntity, BinarySensorEntity):
    entity_description: SonyBdpBinarySensorDescription

    def __init__(
        self,
        coordinator: SonyBdpCoordinator,
        description: SonyBdpBinarySensorDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        return super().available and (
            not self.entity_description.needs_ready or self.coordinator.data.ready
        )

    @property
    def is_on(self) -> bool:
        return self.entity_description.value_fn(self.coordinator.data)
