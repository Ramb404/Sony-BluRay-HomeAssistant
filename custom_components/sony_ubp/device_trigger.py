"""Device triggers: power on or off, disc inserted or removed, content started or stopped.

The coordinator fires a ``sony_ubp_event`` on the bus for each change. This module only listens for that
event, so it depends on nothing but long-stable Home Assistant APIs.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import voluptuous as vol

from homeassistant.components.device_automation import DEVICE_TRIGGER_BASE_SCHEMA
from homeassistant.const import CONF_DEVICE_ID, CONF_DOMAIN, CONF_PLATFORM, CONF_TYPE
from homeassistant.core import CALLBACK_TYPE, Event, HassJob, HomeAssistant, callback

from .const import DOMAIN, EVENT_PLAYER, EVENT_TYPES

if TYPE_CHECKING:
    from homeassistant.helpers.trigger import TriggerActionType, TriggerInfo
    from homeassistant.helpers.typing import ConfigType

TRIGGER_SCHEMA = DEVICE_TRIGGER_BASE_SCHEMA.extend(
    {vol.Required(CONF_TYPE): vol.In(EVENT_TYPES)}
)


async def async_get_triggers(
    hass: HomeAssistant, device_id: str
) -> list[dict[str, str]]:
    return [
        {
            CONF_PLATFORM: "device",
            CONF_DOMAIN: DOMAIN,
            CONF_DEVICE_ID: device_id,
            CONF_TYPE: event_type,
        }
        for event_type in EVENT_TYPES
    ]


async def async_attach_trigger(
    hass: HomeAssistant,
    config: ConfigType,
    action: TriggerActionType,
    trigger_info: TriggerInfo,
) -> CALLBACK_TYPE:
    job = HassJob(action, f"sony_ubp device trigger {config[CONF_TYPE]}")
    trigger_data = trigger_info["trigger_data"]
    device_id = config[CONF_DEVICE_ID]
    event_type = config[CONF_TYPE]

    @callback
    def _handle(event: Event) -> None:
        if event.data.get(CONF_DEVICE_ID) != device_id or event.data.get(CONF_TYPE) != event_type:
            return
        payload: dict[str, Any] = {
            **trigger_data,
            CONF_PLATFORM: "device",
            CONF_DOMAIN: DOMAIN,
            CONF_DEVICE_ID: device_id,
            CONF_TYPE: event_type,
            "event": event,
            "description": f"sony_ubp {event_type}",
        }
        hass.async_run_hass_job(job, {"trigger": payload}, event.context)

    return hass.bus.async_listen(EVENT_PLAYER, _handle)
