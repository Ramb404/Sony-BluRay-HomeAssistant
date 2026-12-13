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
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_SHOW_DIAGNOSTICS
from .coordinator import SonyBdpConfigEntry, SonyBdpCoordinator, SonyBdpData
from .entity import SonyBdpEntity

PARALLEL_UPDATES = 0

# Entities dropped because Activity and Disc format already cover them.
REMOVED_SUFFIXES = ("_content_active", "_disc_present")


@dataclass(frozen=True, kw_only=True)
class SonyBdpBinarySensorDescription(BinarySensorEntityDescription):
    value_fn: Callable[[SonyBdpData], bool]
    # False = stay available (and read "off") while the player is powered down.
    needs_ready: bool = True
    # True = only exists while "Show diagnostic sensors" is ticked.
    option_gated: bool = False


BINARY_SENSORS: tuple[SonyBdpBinarySensorDescription, ...] = (
    SonyBdpBinarySensorDescription(
        key="power",
        translation_key="power",
        device_class=BinarySensorDeviceClass.POWER,
        entity_category=EntityCategory.DIAGNOSTIC,
        option_gated=True,
        value_fn=lambda d: d.ready,
        needs_ready=False,
    ),
    SonyBdpBinarySensorDescription(
        key="cers_viewing",
        name="CERS viewing",
        entity_category=EntityCategory.DIAGNOSTIC,
        option_gated=True,
        value_fn=lambda d: d.viewing,
    ),
    SonyBdpBinarySensorDescription(
        key="dial_running",
        name="DIAL video player running",
        entity_category=EntityCategory.DIAGNOSTIC,
        option_gated=True,
        value_fn=lambda d: d.dial_running,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SonyBdpConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    show_diagnostics = entry.options.get(CONF_SHOW_DIAGNOSTICS, False)

    # The raw CERS and DIAL sensors exist only while the option is on. With it off they are removed
    # from the entity registry, so the device page has no Diagnostic section at all.
    registry = er.async_get(hass)
    diagnostic_suffixes = tuple(
        f"_{d.key}" for d in BINARY_SENSORS if d.option_gated
    )
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        # Replaced by the Activity and Disc format sensors.
        if entity.domain == "binary_sensor" and entity.unique_id.endswith(REMOVED_SUFFIXES):
            registry.async_remove(entity.entity_id)
            continue
        if entity.domain != "binary_sensor" or not entity.unique_id.endswith(diagnostic_suffixes):
            continue
        if not show_diagnostics:
            if entity.disabled_by is not None:
                # A removed entity is remembered with its disabled state and would come back disabled.
                registry.async_update_entity(entity.entity_id, disabled_by=None)
            registry.async_remove(entity.entity_id)
        elif entity.disabled_by is er.RegistryEntryDisabler.INTEGRATION:
            registry.async_update_entity(entity.entity_id, disabled_by=None)

    async_add_entities(
        SonyBdpBinarySensor(coordinator, description)
        for description in BINARY_SENSORS
        if show_diagnostics or not description.option_gated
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
