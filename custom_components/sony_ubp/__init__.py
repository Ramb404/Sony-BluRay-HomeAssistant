"""Sony UBP / BDP-CE Blu-ray player integration (local IP control)."""

from __future__ import annotations

import logging

from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import SonyBdpClient, SonyBdpError, normalize_mac
from .const import (
    CONF_CLIENT_ID,
    CONF_GENERATION,
    CONF_MAC,
    CONF_PIN,
    CONF_QUICK_START,
    DOMAIN,
)
from .coordinator import SonyBdpConfigEntry, SonyBdpCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.MEDIA_PLAYER,
    Platform.REMOTE,
    Platform.SENSOR,
]


# Entities that are off by default from config entry version 1.2 on (raw protocol signals, for troubleshooting).
DIAGNOSTIC_ENTITY_KEYS = ("cers_viewing", "dial_running")


async def async_migrate_entry(hass: HomeAssistant, entry: SonyBdpConfigEntry) -> bool:
    """1.1 -> 1.2: switch the raw CERS and DIAL diagnostic sensors off for players set up earlier.

    New players get them off by default. This runs once; a person who switches one back on afterwards keeps it.
    """
    if entry.version == 1 and entry.minor_version < 2:
        registry = er.async_get(hass)
        suffixes = tuple(f"_{key}" for key in DIAGNOSTIC_ENTITY_KEYS)
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            if (
                entity.domain == "binary_sensor"
                and entity.unique_id.endswith(suffixes)
                and entity.disabled_by is None
            ):
                registry.async_update_entity(
                    entity.entity_id, disabled_by=er.RegistryEntryDisabler.INTEGRATION
                )
        hass.config_entries.async_update_entry(entry, minor_version=2)
    return True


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
    await _async_refresh_stored_info(hass, entry, client, coordinator)
    _async_sync_quick_start_issue(hass, entry)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SonyBdpConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_options_updated(hass: HomeAssistant, entry: SonyBdpConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def _async_refresh_stored_info(
    hass: HomeAssistant,
    entry: SonyBdpConfigEntry,
    client: SonyBdpClient,
    coordinator: SonyBdpCoordinator,
) -> None:
    """When the player is on at startup, top up what was stored about it (one extra request).

    * generation: players added before 0.1.4 do not have it.
    * Wake-on-LAN MAC: if the player now reports a different one (for example it moved between
      Ethernet and Wi-Fi, or the address was typed wrongly at setup), use the reported one for
      Wake-on-LAN. Only this address changes: the device identity (unique id) stays as it was.

    This runs before the update listener is registered, so saving does not trigger a reload.
    Nothing here may stop the integration from loading, so every failure is ignored.
    """
    if not (coordinator.data and coordinator.data.ready):
        return
    try:
        info = await client.get_system_info()
    except SonyBdpError:
        return

    data = dict(entry.data)
    generation = info.get("generation")
    if generation and not data.get(CONF_GENERATION):
        data[CONF_GENERATION] = generation

    reported_mac = info.get("mac")  # already normalised; None if the player did not report one
    if (
        reported_mac
        and reported_mac != normalize_mac(data.get(CONF_MAC))
        and not _mac_belongs_to_other_entry(hass, entry, reported_mac)
    ):
        _LOGGER.info(
            "%s now reports Wake-on-LAN address %s instead of %s; using the reported one",
            entry.title,
            reported_mac,
            data.get(CONF_MAC),
        )
        data[CONF_MAC] = reported_mac
        coordinator.mac = reported_mac

    if data != dict(entry.data):
        hass.config_entries.async_update_entry(entry, data=data)


def _mac_belongs_to_other_entry(
    hass: HomeAssistant, entry: SonyBdpConfigEntry, mac: str
) -> bool:
    """True if another configured player already uses this address (never take it over)."""
    return any(
        other.entry_id != entry.entry_id
        and mac in (other.unique_id, other.data.get(CONF_MAC))
        for other in hass.config_entries.async_entries(DOMAIN)
    )


def _async_sync_quick_start_issue(hass: HomeAssistant, entry: SonyBdpConfigEntry) -> None:
    """Players set up before the Quick Start option existed are asked once (a Repairs item)."""
    issue_id = f"quick_start_choice_{entry.entry_id}"
    if CONF_QUICK_START in entry.options:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key="quick_start_choice",
        translation_placeholders={"name": entry.title},
        data={"entry_id": entry.entry_id},
    )
