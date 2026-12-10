"""Diagnostics (credentials and addresses redacted)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .const import CONF_CLIENT_ID, CONF_MAC, CONF_PIN
from .coordinator import SonyBdpConfigEntry

TO_REDACT = {CONF_PIN, CONF_CLIENT_ID, CONF_MAC, CONF_HOST}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SonyBdpConfigEntry
) -> dict[str, Any]:
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "options": dict(entry.options),
        "update_interval": str(coordinator.update_interval),
        "quick_start": coordinator.quick_start,
        "connection": {
            "last_success": coordinator.last_success,
            "last_failure": coordinator.last_failure,
        },
        "apps": sorted(coordinator.apps),
        "data": {
            "ready": data.ready,
            "reachable": data.reachable,
            "viewing": data.viewing,
            "dial_running": data.dial_running,
            "disc": data.disc,
            "disc_format": data.disc_format,
        },
    }
