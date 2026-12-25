"""Buttons for the handful of remote keys worth a dashboard tile."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_QUICK_START
from .coordinator import SonyBdpConfigEntry, SonyBdpCoordinator
from .entity import SonyBdpEntity

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class SonyBdpButtonDescription(ButtonEntityDescription):
    command: str | None  # None: the Wake-on-LAN button


BUTTONS: tuple[SonyBdpButtonDescription, ...] = (
    SonyBdpButtonDescription(key="eject", translation_key="eject", icon="mdi:eject", command="Eject"),
    SonyBdpButtonDescription(key="home", translation_key="home", icon="mdi:home", command="Home"),
    SonyBdpButtonDescription(
        key="top_menu", translation_key="top_menu", icon="mdi:menu", command="TopMenu"
    ),
)

WAKE_BUTTON = SonyBdpButtonDescription(
    key="wake", translation_key="wake", icon="mdi:power", command=None
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SonyBdpConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    # A limited-mode player has no remote buttons, only a Wake button, and only when the player's
    # Quick Start (Remote Start) is declared on in the options. Anywhere else the Wake button is removed.
    wake = coordinator.limited and entry.options.get(CONF_QUICK_START, False)
    if not wake:
        registry = er.async_get(hass)
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            if entity.domain == "button" and entity.unique_id.endswith("_wake"):
                registry.async_remove(entity.entity_id)
    descriptions = [] if coordinator.limited else list(BUTTONS)
    if wake:
        descriptions.append(WAKE_BUTTON)
    async_add_entities(SonyBdpButton(coordinator, d) for d in descriptions)


class SonyBdpButton(SonyBdpEntity, ButtonEntity):
    entity_description: SonyBdpButtonDescription

    def __init__(
        self, coordinator: SonyBdpCoordinator, description: SonyBdpButtonDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        if self.entity_description.command is None:
            # Always sends the magic packet, whatever state the player is shown in.
            await self.coordinator.async_power_on(force=True)
            return
        await self.coordinator.async_send(self.entity_description.command)
