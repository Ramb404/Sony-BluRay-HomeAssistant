"""Sony UBP / BDP-CE Blu-ray player integration (local IP control)."""

from __future__ import annotations

import hashlib
import logging

from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .client import SonyBdpClient, SonyBdpError, normalize_mac
from .const import (
    CONF_CLIENT_ID,
    CONF_GENERATION,
    CONF_LIMITED,
    CONF_MAC,
    CONF_MODEL,
    CONF_PIN,
    CONF_QUICK_START,
    DOMAIN,
    IRCC_CODES,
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
# Limited mode (no pairing): nothing but the media player and the activity sensor makes sense.
PLATFORMS_LIMITED: list[Platform] = [Platform.MEDIA_PLAYER, Platform.SENSOR]


def _platforms(entry: SonyBdpConfigEntry) -> list[Platform]:
    return PLATFORMS_LIMITED if entry.data.get(CONF_LIMITED) else PLATFORMS


async def async_migrate_entry(hass: HomeAssistant, entry: SonyBdpConfigEntry) -> bool:
    """1.1 -> 1.2: the show_diagnostic_sensors option exists. It is off when missing, so nothing to convert."""
    if entry.version == 1 and entry.minor_version < 2:
        hass.config_entries.async_update_entry(entry, minor_version=2)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SonyBdpConfigEntry) -> bool:
    client = SonyBdpClient(
        async_get_clientsession(hass),
        entry.data[CONF_HOST],
        entry.data.get(CONF_CLIENT_ID) or "limited",
        entry.data.get(CONF_PIN),
    )
    coordinator = SonyBdpCoordinator(hass, entry, client)
    # A powered-off player is a normal state, so this succeeds even when it is off.
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    if coordinator.limited:
        await _async_sync_full_control_issue(hass, entry, client)
    else:
        await _async_refresh_stored_info(hass, entry, client, coordinator)
        await _async_scan_remote_commands(hass, entry, client, coordinator)
        _async_sync_quick_start_issue(hass, entry)

    await hass.config_entries.async_forward_entry_setups(entry, _platforms(entry))
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def async_remove_entry(hass: HomeAssistant, entry: SonyBdpConfigEntry) -> None:
    """Forget the reported-command history and its Repairs items with the player."""
    store = Store(hass, 1, f"{DOMAIN}_{entry.entry_id}_remote_commands")
    try:
        stored = await store.async_load()
    except Exception:  # noqa: BLE001 - removal must always finish
        stored = None
    if isinstance(stored, dict) and isinstance(stored.get("issues"), dict):
        for issue_id in stored["issues"]:
            ir.async_delete_issue(hass, DOMAIN, issue_id)
    await store.async_remove()


async def async_unload_entry(hass: HomeAssistant, entry: SonyBdpConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, _platforms(entry))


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


async def _async_scan_remote_commands(
    hass: HomeAssistant,
    entry: SonyBdpConfigEntry,
    client: SonyBdpClient,
    coordinator: SonyBdpCoordinator,
) -> None:
    """Find newly advertised IRCC commands once per player and report them in Repairs.

    This is deliberately a one-shot startup scan, not part of normal polling. A failed
    or unsupported endpoint must never prevent the integration from loading.
    """
    if coordinator.data is None or not coordinator.data.ready:
        return

    store = Store(hass, 1, f"{DOMAIN}_{entry.entry_id}_remote_commands")
    try:
        stored = await store.async_load()
    except Exception:  # noqa: BLE001 - discovery must not prevent setup
        _LOGGER.warning("Could not load the reported-command history for %s", entry.title)
        return

    if not isinstance(stored, dict):
        stored = {}
    reported_names = stored.get("reported", [])
    if not isinstance(reported_names, list):
        reported_names = []
    reported = {
        name.casefold() for name in reported_names if isinstance(name, str)
    }
    issue_batches = stored.get("issues", {})
    if not isinstance(issue_batches, dict):
        issue_batches = {}

    try:
        commands = await client.get_remote_commands()
    except SonyBdpError as err:
        _LOGGER.debug("Could not scan remote commands for %s: %s", entry.title, err)
        return

    supported = {name.casefold() for name in IRCC_CODES}
    # Retire old Repairs items once every command in that reported batch is supported.
    for issue_id, names in list(issue_batches.items()):
        if isinstance(names, list) and all(
            isinstance(name, str) and name.casefold() in supported for name in names
        ):
            ir.async_delete_issue(hass, DOMAIN, issue_id)
            issue_batches.pop(issue_id, None)

    unknown = {
        name: code
        for name, code in commands.items()
        if name.casefold() not in supported and name.casefold() not in reported
    }
    if not unknown:
        try:
            await store.async_save(
                {"reported": sorted(reported), "issues": issue_batches}
            )
        except Exception:  # noqa: BLE001 - keep setup working if storage is unavailable
            _LOGGER.exception("Could not save the reported-command history for %s", entry.title)
        return

    new_names = sorted(unknown, key=str.casefold)
    # One Repairs item per scan, even when many new commands are discovered together.
    fingerprint = hashlib.sha256(
        "\n".join(name.casefold() for name in new_names).encode()
    ).hexdigest()[:12]
    issue_id = f"unsupported_ircc_{entry.entry_id}_{fingerprint}"
    command_details = "\n".join(f"- `{name}`: `{unknown[name]}`" for name in new_names)
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        # Persistent: it must survive restarts and only go away when the user ignores it.
        is_persistent=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key="unsupported_remote_commands",
        learn_more_url="https://github.com/Ramb404/Sony-BluRay-HomeAssistant/issues",
        translation_placeholders={
            "name": entry.title,
            "model": entry.data.get(CONF_MODEL) or "unknown",
            "commands": command_details,
        },
        data={"entry_id": entry.entry_id, "commands": new_names},
    )
    reported.update(name.casefold() for name in new_names)
    issue_batches[issue_id] = new_names
    try:
        await store.async_save(
            {"reported": sorted(reported), "issues": issue_batches}
        )
    except Exception:  # noqa: BLE001 - keep setup working if storage is unavailable
        _LOGGER.exception("Could not save the reported-command history for %s", entry.title)


async def _async_sync_full_control_issue(
    hass: HomeAssistant, entry: SonyBdpConfigEntry, client: SonyBdpClient
) -> None:
    """A limited-mode player whose control ports answer now (for example after enabling Home Network
    Access Control) is told so. Checked when the integration loads."""
    issue_id = f"full_control_available_{entry.entry_id}"
    try:
        await client.get_system_info()
    except SonyBdpError:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="full_control_available",
        translation_placeholders={"name": entry.title},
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
