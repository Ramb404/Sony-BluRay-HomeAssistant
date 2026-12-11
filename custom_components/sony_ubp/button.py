"""Buttons for the handful of remote keys worth a dashboard tile."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SonyBdpConfigEntry, SonyBdpCoordinator
from .entity import SonyBdpEntity

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class SonyBdpButtonDescription(ButtonEntityDescription):
    command: str


BUTTONS: tuple[SonyBdpButtonDescription, ...] = (
    SonyBdpButtonDescription(key="eject", translation_key="eject", icon="mdi:eject", command="Eject"),
    SonyBdpButtonDescription(key="home", name="Home", icon="mdi:home", command="Home"),
    SonyBdpButtonDescription(
        key="top_menu", name="Top menu", icon="mdi:menu", command="TopMenu"
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SonyBdpConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(SonyBdpButton(coordinator, d) for d in BUTTONS)


class SonyBdpButton(SonyBdpEntity, ButtonEntity):
    entity_description: SonyBdpButtonDescription

    def __init__(
        self, coordinator: SonyBdpCoordinator, description: SonyBdpButtonDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        await self.coordinator.async_send(self.entity_description.command)
