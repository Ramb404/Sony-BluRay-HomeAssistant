"""Config flow: discover or enter a player, pair with its PIN; reauth, reconfigure, options."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlparse

import voluptuous as vol

from homeassistant.components import ssdp
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.ssdp import (
    ATTR_UPNP_FRIENDLY_NAME,
    SsdpServiceInfo,
)

from .client import (
    SonyBdpBusyError,
    SonyBdpClient,
    SonyBdpConnectionError,
    SonyBdpError,
    SonyBdpRefusedError,
    SonyBdpUnsupportedError,
    normalize_mac,
)
from .const import (
    CLIENT_NAME,
    CONF_AUTO_DISCOVERY,
    CONF_CLIENT_ID,
    CONF_MAC,
    CONF_MODEL,
    CONF_PIN,
    CONF_SCAN_INTERVAL,
    DEFAULT_NAME,
    CONF_SCAN_INTERVAL_OFF,
    CONF_SCAN_INTERVAL_ON,
    DEFAULT_SCAN_INTERVAL_OFF,
    DEFAULT_SCAN_INTERVAL_ON,
    DOMAIN,
    IRCC_SSDP_ST,
)

_LOGGER = logging.getLogger(__name__)

# The player's network stack is slow to answer right after boot or a burst of
# discovery traffic, so a failed first probe is retried before giving up.
PROBE_ATTEMPTS = 3
PROBE_RETRY_DELAY = 3.0

PORT_LABELS = {
    50001: "remote buttons",
    50002: "control",
    50004: "service 50004",
    50201: "device description",
    50202: "app launcher",
    52323: "media renderer",
    54400: "streaming",
    10000: "extra API",
}

PIN_SCHEMA = vol.Schema({vol.Required(CONF_PIN): str})
MANUAL_CHOICE = "__manual__"


def _host_from_location(location: str | None) -> str | None:
    return urlparse(location or "").hostname


class SonyBdpConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a player. The player must be ON during setup."""

    VERSION = 1

    def __init__(self) -> None:
        self._client: SonyBdpClient | None = None
        self._host = ""
        self._mac: str | None = None
        self._model: str | None = None
        self._found_name: str | None = None
        self._auto_discovery = True
        self._diagnostic = ""

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SonyBdpOptionsFlow:
        return SonyBdpOptionsFlow()

    # ------------------------------------------------------------------- helpers

    def _new_client(self, host: str) -> SonyBdpClient:
        return SonyBdpClient(
            async_get_clientsession(self.hass),
            host,
            f"homeassistant-{uuid.uuid4().hex[:12]}",
        )

    async def _probe_system_info(self, client: SonyBdpClient) -> dict[str, Any]:
        """getSystemInformation, retried a few times when the player does not answer."""
        for attempt in range(PROBE_ATTEMPTS):
            try:
                return await client.get_system_info()
            except SonyBdpUnsupportedError:
                raise
            except SonyBdpConnectionError:
                if attempt == PROBE_ATTEMPTS - 1:
                    raise
                await asyncio.sleep(PROBE_RETRY_DELAY)
        raise AssertionError("unreachable")  # pragma: no cover

    async def _async_diagnostic(self, client: SonyBdpClient, err: SonyBdpError) -> str:
        """A plain-language summary to paste into an issue. Ports that answered are left out."""
        ports = await client.probe_ports()
        words = {
            "refused": "refused the connection",
            "timeout": "did not answer",
            "error": "could not be checked",
        }
        problems = [
            f"{PORT_LABELS.get(port, 'port')} (port {port}) {words.get(state, state)}"
            for port, state in ports.items()
            if state != "open"
        ]
        if not problems:
            summary = "Every network port checked on the player answered."
        elif len(problems) == len(ports):
            summary = (
                "Nothing on the player answered. It is probably off, in deep standby, "
                "or the IP address is wrong."
            )
        else:
            summary = "Not working: " + "; ".join(problems) + "."
        detail = str(err).replace(client.host, "player")
        _LOGGER.warning("Setup could not use %s. %s Error: %s", client.host, summary, detail)
        return f"{summary} (Error: {detail})"

    async def _async_validate_host(
        self, host: str, manual_mac: str | None = None
    ) -> str | None:
        """Probe a host. Returns an error key, or None after storing what we learned."""
        client = self._new_client(host)
        self._diagnostic = ""
        try:
            info = await self._probe_system_info(client)
        except SonyBdpError as err:
            self._diagnostic = await self._async_diagnostic(client, err)
            if isinstance(err, SonyBdpRefusedError):
                return "port_refused"
            if isinstance(err, SonyBdpUnsupportedError):
                return "unsupported_model"
            return "cannot_connect"
        mac = info["mac"] or normalize_mac(manual_mac)
        if mac is None:
            return "mac_required"
        await self.async_set_unique_id(mac)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        self._client = client
        self._host = host
        self._mac = mac
        self._model = await client.get_model()
        return None

    def _show_manual(self, errors: dict[str, str] | None = None) -> ConfigFlowResult:
        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema(
                {vol.Required(CONF_HOST): str, vol.Optional(CONF_MAC): str}
            ),
            errors=errors or {},
            description_placeholders={"diagnostic": self._diagnostic},
        )

    async def _async_find_players(self) -> dict[str, str]:
        """Players SSDP has seen, as {host: label}. Anything that is not a BDP-CE player is dropped."""
        infos = await ssdp.async_get_discovery_info_by_st(self.hass, IRCC_SSDP_ST)
        configured = {entry.unique_id for entry in self._async_current_entries()}
        found: dict[str, str] = {}
        for info in infos:
            host = _host_from_location(info.ssdp_location)
            if not host or host in found:
                continue
            try:
                system = await self._probe_system_info(self._new_client(host))
            except SonyBdpError:
                continue  # a TV or something else that also speaks IRCC
            if system["mac"] in configured:
                continue
            name = info.upnp.get(ATTR_UPNP_FRIENDLY_NAME) or DEFAULT_NAME
            found[host] = f"{name} ({host})"
        return found

    # ----------------------------------------------------------------- new device

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """First step: search automatically, or type the address."""
        if user_input is not None:
            self._auto_discovery = user_input[CONF_AUTO_DISCOVERY]
            if self._auto_discovery:
                return await self.async_step_discover()
            return self._show_manual()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_AUTO_DISCOVERY, default=True): bool}
            ),
        )

    async def async_step_discover(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            choice = user_input[CONF_HOST]
            if choice == MANUAL_CHOICE:
                return self._show_manual()
            error = await self._async_validate_host(choice)
            if error is None:
                return await self.async_step_pair()
            return self._show_manual({"base": error})

        players = await self._async_find_players()
        if not players:
            return self._show_manual({"base": "none_found"})
        return self.async_show_form(
            step_id="discover",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST): vol.In(
                        {**players, MANUAL_CHOICE: "Enter an address manually"}
                    )
                }
            ),
        )

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            error = await self._async_validate_host(
                user_input[CONF_HOST].strip(), user_input.get(CONF_MAC)
            )
            if error is None:
                return await self.async_step_pair()
            errors["base"] = error
        return self._show_manual(errors)

    async def async_step_ssdp(
        self, discovery_info: SsdpServiceInfo
    ) -> ConfigFlowResult:
        """A player announced itself on the network."""
        host = _host_from_location(discovery_info.ssdp_location)
        if not host:
            return self.async_abort(reason="not_supported")
        client = self._new_client(host)
        try:
            system = await client.get_system_info()
        except SonyBdpError:
            return self.async_abort(reason="not_supported")
        mac = system["mac"]
        if mac is None:
            return self.async_abort(reason="not_supported")

        await self.async_set_unique_id(mac)
        entry = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, mac)
        if entry is not None:
            # Known player: follow its address if auto discovery is on for it.
            if entry.options.get(CONF_AUTO_DISCOVERY, True):
                self._abort_if_unique_id_configured(updates={CONF_HOST: host})
            return self.async_abort(reason="already_configured")

        self._client = client
        self._host = host
        self._mac = mac
        self._model = await client.get_model()
        self._found_name = (
            discovery_info.upnp.get(ATTR_UPNP_FRIENDLY_NAME)
            or self._model
            or DEFAULT_NAME
        )
        self.context["title_placeholders"] = {"name": self._found_name}
        return await self.async_step_confirm()

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return await self.async_step_pair()
        self._set_confirm_only()
        return self.async_show_form(
            step_id="confirm",
            description_placeholders={"name": self._found_name or DEFAULT_NAME, "host": self._host},
        )

    async def async_step_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        assert self._client is not None
        errors: dict[str, str] = {}
        if user_input is None:
            try:
                needs_pin = await self._client.begin_pairing(CLIENT_NAME)
            except SonyBdpBusyError:
                return self.async_abort(reason="busy")
            except SonyBdpError:
                return self.async_abort(reason="cannot_connect")
            if not needs_pin:
                return self._create_entry(None)
        else:
            try:
                paired = await self._client.complete_pairing(
                    user_input[CONF_PIN].strip(), CLIENT_NAME
                )
            except SonyBdpBusyError:
                errors["base"] = "busy"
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
            step_id="pair",
            data_schema=PIN_SCHEMA,
            errors=errors,
            description_placeholders={"diagnostic": ""},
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
            options={CONF_AUTO_DISCOVERY: self._auto_discovery},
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
            except SonyBdpBusyError:
                return self.async_abort(reason="busy")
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
            except SonyBdpBusyError:
                errors["base"] = "busy"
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
            step_id="reauth_confirm",
            data_schema=PIN_SCHEMA,
            errors=errors,
            description_placeholders={"diagnostic": ""},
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
                info = await self._probe_system_info(client)
            except SonyBdpError as err:
                self._diagnostic = await self._async_diagnostic(client, err)
                if isinstance(err, SonyBdpRefusedError):
                    errors["base"] = "port_refused"
                elif isinstance(err, SonyBdpUnsupportedError):
                    errors["base"] = "unsupported_model"
                else:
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
            description_placeholders={"diagnostic": self._diagnostic},
        )


# Any positive number of seconds is accepted; the recommended minimums are
# advice only (see the option descriptions) and a warning is logged below them.
_interval_validator = vol.All(vol.Coerce(float), vol.Range(min=0, min_included=False))


class SonyBdpOptionsFlow(OptionsFlow):
    """Polling interval and auto discovery."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SCAN_INTERVAL_ON,
                        default=options.get(
                            CONF_SCAN_INTERVAL_ON,
                            options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_ON),
                        ),
                    ): _interval_validator,
                    vol.Required(
                        CONF_SCAN_INTERVAL_OFF,
                        default=options.get(
                            CONF_SCAN_INTERVAL_OFF, DEFAULT_SCAN_INTERVAL_OFF
                        ),
                    ): _interval_validator,
                    vol.Required(
                        CONF_AUTO_DISCOVERY,
                        default=options.get(CONF_AUTO_DISCOVERY, True),
                    ): bool,
                }
            ),
        )
