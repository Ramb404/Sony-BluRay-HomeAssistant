"""Config flow: host -> PIN pairing, plus reauth, reconfigure and options."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import SonyBdpClient, SonyBdpError, normalize_mac
from .const import (
    CLIENT_NAME,
    CONF_CLIENT_ID,
    CONF_MAC,
    CONF_MODEL,
    CONF_PIN,
    CONF_SCAN_INTERVAL,
    DEFAULT_NAME,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

PIN_SCHEMA = vol.Schema({vol.Required(CONF_PIN): str})


class SonyBdpConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a player. The player must be ON during setup."""

    VERSION = 1

    def __init__(self) -> None:
        self._client: SonyBdpClient | None = None
        self._host = ""
        self._mac: str | None = None
        self._model: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SonyBdpOptionsFlow:
        return SonyBdpOptionsFlow()

    # ---------------------------------------------------------------- new device

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            client = SonyBdpClient(
                async_get_clientsession(self.hass),
                host,
                f"homeassistant-{uuid.uuid4().hex[:12]}",
            )
            try:
                info = await client.get_system_info()
            except SonyBdpError:
                errors["base"] = "cannot_connect"
            else:
                mac = info["mac"] or normalize_mac(user_input.get(CONF_MAC))
                if mac is None:
                    errors["base"] = "mac_required"
                else:
                    await self.async_set_unique_id(mac)
                    self._abort_if_unique_id_configured(updates={CONF_HOST: host})
                    self._client = client
                    self._host = host
                    self._mac = mac
                    self._model = await client.get_model()
                    return await self.async_step_pair()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_HOST): str, vol.Optional(CONF_MAC): str}
            ),
            errors=errors,
        )

    async def async_step_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        assert self._client is not None
        errors: dict[str, str] = {}
        if user_input is None:
            try:
                needs_pin = await self._client.begin_pairing(CLIENT_NAME)
            except SonyBdpError:
                return self.async_abort(reason="cannot_connect")
            if not needs_pin:
                return self._create_entry(None)
        else:
            try:
                paired = await self._client.complete_pairing(
                    user_input[CONF_PIN].strip(), CLIENT_NAME
                )
            except SonyBdpError:
                errors["base"] = "cannot_connect"
            else:
                if paired:
                    return self._create_entry(self._client.pin)
                errors["base"] = "invalid_auth"
                try:
                    # A wrong PIN needs a fresh one: restart registration.
                    await self._client.begin_pairing(CLIENT_NAME)
                except SonyBdpError:
                    errors["base"] = "cannot_connect"
        return self.async_show_form(
            step_id="pair", data_schema=PIN_SCHEMA, errors=errors
        )

    def _create_entry(self, pin: str | None) -> ConfigFlowResult:
        assert self._client is not None
        return self.async_create_entry(
            title=self._model or DEFAULT_NAME,
            data={
                CONF_HOST: self._host,
                CONF_CLIENT_ID: self._client.client_id,
                CONF_PIN: pin,
                CONF_MAC: self._mac,
                CONF_MODEL: self._model,
            },
        )

    # -------------------------------------------------------------------- reauth

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if self._client is None:
            self._client = SonyBdpClient(
                async_get_clientsession(self.hass),
                entry.data[CONF_HOST],
                entry.data[CONF_CLIENT_ID],
            )
        client = self._client
        if user_input is None:
            try:
                needs_pin = await client.begin_pairing(CLIENT_NAME)
            except SonyBdpError:
                return self.async_abort(reason="cannot_connect")
            if not needs_pin:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PIN: None}
                )
        else:
            try:
                paired = await client.complete_pairing(
                    user_input[CONF_PIN].strip(), CLIENT_NAME
                )
            except SonyBdpError:
                errors["base"] = "cannot_connect"
            else:
                if paired:
                    return self.async_update_reload_and_abort(
                        entry, data_updates={CONF_PIN: client.pin}
                    )
                errors["base"] = "invalid_auth"
                try:
                    await client.begin_pairing(CLIENT_NAME)
                except SonyBdpError:
                    errors["base"] = "cannot_connect"
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=PIN_SCHEMA, errors=errors
        )

    # --------------------------------------------------------------- reconfigure

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            client = SonyBdpClient(
                async_get_clientsession(self.hass), host, entry.data[CONF_CLIENT_ID]
            )
            try:
                info = await client.get_system_info()
            except SonyBdpError:
                errors["base"] = "cannot_connect"
            else:
                if info["mac"] and info["mac"] != entry.unique_id:
                    errors["base"] = "wrong_device"
                else:
                    return self.async_update_reload_and_abort(
                        entry, data_updates={CONF_HOST: host}
                    )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {vol.Required(CONF_HOST, default=entry.data[CONF_HOST]): str}
            ),
            errors=errors,
        )


class SonyBdpOptionsFlow(OptionsFlow):
    """Polling interval."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SCAN_INTERVAL, default=current): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                    )
                }
            ),
        )
