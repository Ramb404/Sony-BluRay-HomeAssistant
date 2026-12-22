"""Disc inserted and removed as triggers on the existing media player.

Newer Home Assistant versions build a device's trigger list from its entities. Power and content changes are
already offered by the media player itself; only the disc is not. Both triggers listen for the same
``sony_ubp_event`` as the device triggers. Older Home Assistant versions get nothing from this module.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.const import CONF_DEVICE_ID, CONF_TARGET, CONF_TYPE
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import trigger as trigger_helper

from .const import DOMAIN, EVENT_DISC_INSERTED, EVENT_DISC_REMOVED, EVENT_PLAYER

# The class based trigger API these need. Anything older simply has no such triggers.
SUPPORTED = hasattr(getattr(trigger_helper, "Trigger", None), "async_attach_runner") and hasattr(
    trigger_helper, "TriggerConfig"
)

if SUPPORTED:
    from homeassistant.helpers import target as target_helper

    class DiscTrigger(trigger_helper.Trigger):
        """Fires for a disc change on any targeted player."""

        _event_type: str

        @classmethod
        async def async_validate_config(
            cls, hass: HomeAssistant, config: dict[str, Any]
        ) -> dict[str, Any]:
            schema = vol.Schema(
                {
                    vol.Required(CONF_TARGET): cv.TARGET_FIELDS,
                    vol.Optional("options", default={}): {},
                }
            )
            return schema(config)

        def __init__(self, hass: HomeAssistant, config: Any) -> None:
            super().__init__(hass, config)
            self._target = config.target or {}

        def _targeted_player(self, device_id: str) -> str | None:
            """The media player of this device, if the target covers it (directly, by area, label ...)."""
            selected = target_helper.async_extract_referenced_entity_ids(
                self._hass, target_helper.TargetSelection(self._target)
            )
            registry = er.async_get(self._hass)
            for entity_id in sorted(selected.referenced | selected.indirectly_referenced):
                entity = registry.async_get(entity_id)
                if (
                    entity is not None
                    and entity.platform == DOMAIN
                    and entity.domain == "media_player"
                    and entity.device_id == device_id
                ):
                    return entity_id
            return None

        async def async_attach_runner(
            self, run_action: Any, did_not_trigger: Any = None
        ) -> CALLBACK_TYPE:
            @callback
            def _handle(event: Event) -> None:
                if event.data.get(CONF_TYPE) != self._event_type:
                    return
                entity_id = self._targeted_player(event.data[CONF_DEVICE_ID])
                if entity_id is None:
                    return
                run_action(
                    {
                        "entity_id": entity_id,
                        CONF_DEVICE_ID: event.data[CONF_DEVICE_ID],
                        "disc_format": event.data.get("disc_format"),
                    },
                    f"sony_ubp {self._event_type}",
                    event.context,
                )

            return self._hass.bus.async_listen(EVENT_PLAYER, _handle)

    class DiscInsertedTrigger(DiscTrigger):
        _event_type = EVENT_DISC_INSERTED

    class DiscRemovedTrigger(DiscTrigger):
        _event_type = EVENT_DISC_REMOVED

    async def async_get_triggers(hass: HomeAssistant) -> dict[str, type[trigger_helper.Trigger]]:
        return {
            EVENT_DISC_INSERTED: DiscInsertedTrigger,
            EVENT_DISC_REMOVED: DiscRemovedTrigger,
        }
