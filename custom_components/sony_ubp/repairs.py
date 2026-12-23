"""Repair flow that asks existing users whether Quick Start is enabled on their player."""

from __future__ import annotations

import voluptuous as vol

from homeassistant import config_entries, data_entry_flow
from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant

from .const import CONF_QUICK_START, DOMAIN

ISSUE_PREFIX = "quick_start_choice_"


class QuickStartRepairFlow(RepairsFlow):
    """Ask once, store the answer in the options, and the issue goes away."""

    def __init__(self, entry_id: str) -> None:
        self._entry_id = entry_id

    async def async_step_init(
        self, user_input: dict[str, str | int | float | None] | None = None
    ) -> data_entry_flow.FlowResult:
        # Home Assistant calls this step with the issue's data as user_input, so it
        # cannot hold the form: the form lives in the confirm step.
        return await self.async_step_confirm()

    async def async_step_confirm(
        self, user_input: dict[str, bool] | None = None
    ) -> data_entry_flow.FlowResult:
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None:
            return self.async_abort(reason="entry_missing")
        if user_input is not None:
            self.hass.config_entries.async_update_entry(
                entry,
                options={**entry.options, CONF_QUICK_START: user_input[CONF_QUICK_START]},
            )
            if hasattr(config_entries, "OptionsFlowWithReload"):  # else the update listener does it
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
            return self.async_create_entry(data={})
        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema(
                {vol.Required(CONF_QUICK_START, default=False): bool}
            ),
            description_placeholders={"name": entry.title},
        )


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, str | int | float | None] | None
) -> RepairsFlow:
    """Create the flow for the issue raised in __init__.py."""
    assert data and isinstance(data.get("entry_id"), str)
    return QuickStartRepairFlow(data["entry_id"])
