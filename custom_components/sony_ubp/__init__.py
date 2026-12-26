"""Sony UBP / BDP-CE Blu-ray player integration (local IP control)."""

from __future__ import annotations

import hashlib
import logging
from urllib.parse import urlencode

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import service
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .client import SonyBdpClient, SonyBdpError, normalize_mac
from .const import (
    KNOWN_PLAYER_ONLY_FOLDED,
    CONF_CLIENT_ID,
    CONF_GENERATION,
    CONF_LIMITED,
    CONF_MAC,
    CONF_MODEL,
    CONF_PIN,
    CONF_SKIPPED,
    CONF_QUICK_START,
    DOMAIN,
    IRCC_CODES,
)
from .coordinator import SonyBdpConfigEntry, SonyBdpCoordinator

REPORT_URL = "https://github.com/Ramb404/Sony-BluRay-HomeAssistant/issues/new"
_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.MEDIA_PLAYER,
    Platform.REMOTE,
    Platform.SENSOR,
]
# Limited mode (no pairing): nothing but the media player and the activity sensor makes sense.
PLATFORMS_LIMITED: list[Platform] = [Platform.MEDIA_PLAYER, Platform.SENSOR, Platform.BUTTON]


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the eject action up front, so it exists even when no player has loaded.

    Older Home Assistant versions cannot do that; media_player.py registers it there.
    """
    if hasattr(service, "async_register_platform_entity_service"):
        service.async_register_platform_entity_service(
            hass, DOMAIN, "eject", entity_domain=Platform.MEDIA_PLAYER, schema=None, func="async_eject"
        )
    return True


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
        if coordinator.offline_at_startup:
            # Nothing to ask; drop the notice, as a failed check does.
            ir.async_delete_issue(hass, DOMAIN, f"full_control_available_{entry.entry_id}")
        elif not entry.data.get(CONF_SKIPPED):  # a chosen skip is not worth a nag
            await _async_sync_full_control_issue(hass, entry, client)
    else:
        # Paired after limited mode (Reconfigure): the old "full control available" notice is moot.
        ir.async_delete_issue(hass, DOMAIN, f"full_control_available_{entry.entry_id}")
        await _async_refresh_stored_info(hass, entry, client, coordinator)
        await _async_scan_remote_commands(hass, entry, client, coordinator)
        coordinator.command_scan = lambda: _async_scan_remote_commands(
            hass, entry, client, coordinator
        )
        _async_sync_quick_start_issue(hass, entry)

    await hass.config_entries.async_forward_entry_setups(entry, _platforms(entry))
    # Newer versions reload from the options flow; an update listener there is deprecated.
    if not hasattr(config_entries, "OptionsFlowWithReload"):
        entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    if coordinator.first_scan_pending:
        entry.async_create_background_task(
            hass, coordinator.async_request_refresh(), "sony_ubp first app scan"
        )
    return True


async def async_remove_entry(hass: HomeAssistant, entry: SonyBdpConfigEntry) -> None:
    prefix = _commands_issue_prefix(entry)
    for issue in list(ir.async_get(hass).issues.values()):
        if issue.domain == DOMAIN and issue.issue_id.startswith(prefix):
            ir.async_delete_issue(hass, DOMAIN, issue.issue_id)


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


def _commands_issue_prefix(entry: SonyBdpConfigEntry) -> str:
    return f"unsupported_commands_{entry.entry_id}"


async def _async_scan_remote_commands(
    hass: HomeAssistant,
    entry: SonyBdpConfigEntry,
    client: SonyBdpClient,
    coordinator: SonyBdpCoordinator,
    *,
    force: bool = False,
) -> int | None:
    """Ask the player for its remote command list and report commands we lack.

    Runs once at start and on request (the Advanced option). One Repairs item per
    player, persistent across restarts. The item's id carries a fingerprint of the
    unknown names, so a new command (for example after a firmware update) raises a
    fresh item even if the old one was ignored. With force=True an ignored item
    comes back. A failed scan never stops setup, and nothing is blocked.
    Returns how many unsupported commands were found, or None when the player could not be asked.
    """
    if coordinator.data is None or not coordinator.data.ready:
        return None
    try:
        commands = await client.get_remote_commands()
    except SonyBdpError as err:
        _LOGGER.debug("Could not scan remote commands for %s: %s", entry.title, err)
        return None

    supported = {name.casefold() for name in IRCC_CODES}
    extras = {n: c for n, c in sorted(commands.items(), key=lambda i: i[0].casefold())
              if n.casefold() not in supported}
    # Everything the player lists is accepted by name; only names we have never seen raise the notice.
    unknown = {n: c for n, c in extras.items() if n.casefold() not in KNOWN_PLAYER_ONLY_FOLDED}
    coordinator.player_commands = dict(commands)
    coordinator.extra_commands = {n.casefold(): code for n, code in extras.items()}
    coordinator.commands_scanned = True
    prefix = _commands_issue_prefix(entry)
    fingerprint = hashlib.sha256(
        "\n".join(n.casefold() for n in unknown).encode()
    ).hexdigest()[:10]
    issue_id = f"{prefix}_{fingerprint}"
    for existing in list(ir.async_get(hass).issues.values()):
        if existing.domain == DOMAIN and existing.issue_id.startswith(prefix):
            if not unknown or existing.issue_id != issue_id or force:
                ir.async_delete_issue(hass, DOMAIN, existing.issue_id)
    if not unknown:
        return 0

    model = entry.data.get(CONF_MODEL) or "unknown"
    listing = "\n".join(f"{name}: {code}" for name, code in unknown.items())
    integration = await async_get_integration(hass, DOMAIN)
    report_url = REPORT_URL + "?" + urlencode(
        {
            "template": "new_commands.yml",
            "title": f"[Commands] {model}: {', '.join(unknown)}"[:200],
            "model": model,
            "commands": listing,
            "version": str(integration.version),
        }
    )
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        is_persistent=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key="unsupported_remote_commands",
        learn_more_url=report_url,
        translation_placeholders={
            "name": entry.title,
            "model": model,
            "commands": "\n".join(f"- `{n}`" for n in unknown),
        },
    )
    return len(unknown)


async def async_scan_remote_commands(hass: HomeAssistant, entry: SonyBdpConfigEntry) -> int | None:
    """The Advanced option 'Scan for unused commands now'."""
    coordinator = entry.runtime_data
    return await _async_scan_remote_commands(
        hass, entry, coordinator.client, coordinator, force=True
    )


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
