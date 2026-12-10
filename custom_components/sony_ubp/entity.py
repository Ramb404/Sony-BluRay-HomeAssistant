"""Base entity."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_GENERATION, CONF_MODEL, DOMAIN
from .coordinator import SonyBdpCoordinator


class SonyBdpEntity(CoordinatorEntity[SonyBdpCoordinator]):
    """Common device info and naming."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SonyBdpCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.unique_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.unique_id)},
            manufacturer="Sony",
            model=entry.data.get(CONF_MODEL) or "BDP-CE Blu-ray Player",
            hw_version=entry.data.get(CONF_GENERATION),
            name=entry.title,
            connections=(
                {(CONNECTION_NETWORK_MAC, coordinator.mac)} if coordinator.mac else set()
            ),
        )

    @property
    def available(self) -> bool:
        # Unavailable (not "off") when Quick Start is on and the player answers nothing at all.
        return super().available and self.coordinator.data.reachable
