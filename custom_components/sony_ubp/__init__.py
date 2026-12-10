"""Sony UBP / BDP-CE Blu-ray player integration (local IP control)."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import SonyBdpClient, SonyBdpError
from .const import CONF_CLIENT_ID, CONF_GENERATION, CONF_PIN
from .coordinator import SonyBdpConfigEntry, SonyBdpCoordinator

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.MEDIA_PLAYER,
    Platform.REMOTE,
    Platform.SENSOR,
]


async def async_setup_entry(hass: HomeAssistant, entry: SonyBdpConfigEntry) -> bool:
    client = SonyBdpClient(
        async_get_clientsession(hass),
        entry.data[CONF_HOST],
        entry.data[CONF_CLIENT_ID],
        entry.data.get(CONF_PIN),
    )
    coordinator = SonyBdpCoordinator(hass, entry, client)
    # A powered-off player is a normal state, so this succeeds even when it is off.
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await _async_backfill_generation(hass, entry, client, coordinator)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SonyBdpConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_options_updated(hass: HomeAssistant, entry: SonyBdpConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def _async_backfill_generation(
    hass: HomeAssistant,
    entry: SonyBdpConfigEntry,
    client: SonyBdpClient,
    coordinator: SonyBdpCoordinator,
) -> None:
    """Players added before 0.1.4 have no stored generation: read it once if the player is on.

    This runs before the update listener is registered, so saving does not trigger a reload.
    """
    if entry.data.get(CONF_GENERATION) or not (coordinator.data and coordinator.data.ready):
        return
    try:
        generation = (await client.get_system_info()).get("generation")
    except SonyBdpError:
        return
    if generation:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_GENERATION: generation}
        )
