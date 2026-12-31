"""Config flow: discover or enter a player, pair with its PIN; reauth, reconfigure, options."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlparse

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.components import ssdp
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from homeassistant.helpers.service_info.ssdp import (
    ATTR_UPNP_FRIENDLY_NAME,
    SsdpServiceInfo,
)

from . import async_scan_remote_commands
from .client import (
    SonyBdpBusyError,
    SonyBdpClient,
    SonyBdpConnectionError,
    SonyBdpError,
    SonyBdpRefusedError,
    SonyBdpUnsupportedError,
    is_bare_mac,
    normalize_mac,
)
from .const import (
    CONF_ALWAYS_SEND,
    IRCC_CODES,
    CLIENT_NAME,
    CONF_APP_SCAN_INTERVAL,
    CONF_AUTO_DISCOVERY,
    CONF_CLIENT_ID,
    CONF_MAC,
    CONF_GENERATION,
    CONF_LIMITED,
    CONF_SKIPPED,
    CONF_MODEL,
    CONF_PIN,
    CONF_QUICK_START,
    CONF_SCAN_INTERVAL,
    DEFAULT_NAME,
    CONF_SCAN_INTERVAL_OFF,
    CONF_SCAN_INTERVAL_ON,
    CONF_SHOW_DIAGNOSTICS,
    DEFAULT_SCAN_INTERVAL_OFF,
    DEFAULT_APP_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL_ON,
    DOMAIN,
    IRCC_SSDP_ST,
    PORT_CERS,
)

_LOGGER = logging.getLogger(__name__)

# The player's network stack is slow to answer right after boot or a burst of
# discovery traffic, so a failed first probe is retried before giving up.
PROBE_ATTEMPTS = 3
PROBE_RETRY_DELAY = 3.0

PIN_SCHEMA = vol.Schema({vol.Required(CONF_PIN): str})
PAIR_SCHEMA = vol.Schema(
    {vol.Optional(CONF_PIN, default=""): str, vol.Required("skip_pairing", default=False): bool}
)
MANUAL_CHOICE = "manual"


def _host_from_location(location: str | None) -> str | None:
    return urlparse(location or "").hostname

# Reloads the entry when the options change. Before Home Assistant 2025.8 an update listener does that.
OptionsFlowBase: type[OptionsFlow] = getattr(config_entries, "OptionsFlowWithReload", OptionsFlow)


class SonyBdpConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a player. The player must be ON during setup."""

    VERSION = 1
    MINOR_VERSION = 2

    def __init__(self) -> None:
        self._client: SonyBdpClient | None = None
        self._host = ""
        self._mac: str | None = None
        self._model: str | None = None
        self._player_name: str | None = None
        self._generation: str | None = None
        self._found_name: str | None = None
        self._auto_discovery = True
        self._limited = False
        self._skipped = False
        self._confirm_mac = False  # a MAC typed without separators is in use
        self._after_confirm_mac = ""
        self._new_address: tuple[str, str] = ("", "")  # host and MAC awaiting confirmation
        self._placeholders = {"diagnostic": "", "reason": ""}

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

    def _entry_using(self, mac: str | None) -> ConfigEntry | None:
        """The configured player with this address: its identity, or the address it reports now.

        The two differ once a player has moved between Ethernet and Wi-Fi.
        """
        if mac is None:
            return None
        entries = self._async_current_entries(include_ignore=False)
        return next(
            (e for e in entries if e.unique_id == mac),
            next((e for e in entries if e.data.get(CONF_MAC) == mac), None),
        )

    async def _async_identify(self, mac: str) -> None:
        """Use the identity of the configured player that has this address, if one does."""
        entry = self._entry_using(mac)
        await self.async_set_unique_id(entry.unique_id if entry else mac)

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

    async def _async_classify(self, client: SonyBdpClient, err: SonyBdpError) -> str:
        """Turn a failed probe into an error key and fill in the message placeholders.

        The player's other ports are checked too, so the message can say which ones
        refused or did not answer.
        """
        ports = await client.probe_ports()
        if isinstance(err, SonyBdpRefusedError) and ports.get(PORT_CERS) == "open":
            ports[PORT_CERS] = "refused"  # the probe raced a restart; trust the real request
        failed = {port: state for port, state in ports.items() if state != "open"}
        reason = str(err).replace(client.host, "device")
        self._placeholders = {
            "diagnostic": ", ".join(f"Port {port} {state}" for port, state in failed.items()),
            "reason": reason,
        }
        if isinstance(err, SonyBdpUnsupportedError):
            key = "unsupported_model"
        elif failed and all(state == "timeout" for state in failed.values()) and len(failed) == len(ports):
            key = "cannot_connect"  # nothing answered at all
        elif failed:
            key = "device_unavailable"
        else:
            key = "unknown_error"
        _LOGGER.warning(
            "Setup could not use %s: %s (%s). Port states: %s", client.host, key, reason, ports
        )
        return key

    async def _async_validate_host(
        self, host: str, manual_mac: str | None = None
    ) -> str | None:
        """Probe a host. Returns an error key, or None after storing what we learned."""
        client = self._new_client(host)
        self._placeholders = {"diagnostic": "", "reason": ""}
        try:
            info = await self._probe_system_info(client)
        except SonyBdpError as err:
            if isinstance(err, SonyBdpConnectionError):
                limited = await self._async_try_limited(client, host, manual_mac)
                if limited is not None:
                    return limited
            return await self._async_classify(client, err)
        self._confirm_mac = info["mac"] is None and is_bare_mac(manual_mac)
        mac = info["mac"] or normalize_mac(manual_mac)
        if mac is None:
            return "mac_required"
        await self._async_identify(mac)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        self._client = client
        self._host = host
        self._mac = mac
        descriptor = await client.get_descriptor()
        self._model = descriptor["model"]
        self._player_name = descriptor["name"]
        self._generation = info.get("generation")
        return None

    async def _async_try_limited(
        self, client: SonyBdpClient, host: str, manual_mac: str | None
    ) -> str | None:
        """The control ports are unreachable. If the app launcher answers, offer limited mode.

        Returns "limited" (go to the limited step), "mac_required", or None if it is not a player.
        """
        try:
            dial = await client.get_dial_info()
        except SonyBdpError:
            return None
        self._confirm_mac = dial["mac"] is None and is_bare_mac(manual_mac)
        mac = dial["mac"] or normalize_mac(manual_mac)
        if mac is None:
            return "mac_required"
        await self._async_identify(mac)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        descriptor = await client.get_descriptor()
        self._client = client
        self._host = host
        self._mac = mac
        self._model = descriptor["model"]
        self._player_name = descriptor["name"]
        self._generation = None
        self._limited = True
        _LOGGER.warning("Setup of %s: control ports unreachable, offering limited mode", host)
        return "limited"

    def _show_manual(self, errors: dict[str, str] | None = None) -> ConfigFlowResult:
        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema(
                {vol.Required(CONF_HOST): str, vol.Optional(CONF_MAC): str}
            ),
            errors=errors or {},
            description_placeholders=self._placeholders,
        )

    async def _async_find_players(self) -> dict[str, str]:
        """Players SSDP has seen, as {host: label}. Anything that is not a BDP-CE player is dropped."""
        infos = await ssdp.async_get_discovery_info_by_st(self.hass, IRCC_SSDP_ST)
        entries = self._async_current_entries()
        configured = {entry.unique_id for entry in entries}
        configured |= {entry.data.get(CONF_MAC) for entry in entries}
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
            if error == "limited":
                return await self.async_step_limited()
            return self._show_manual({"base": error})

        players = await self._async_find_players()
        if not players:
            return self._show_manual({"base": "none_found"})
        return self.async_show_form(
            step_id="discover",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=value, label=label)
                                for value, label in {**players, MANUAL_CHOICE: "Enter an address manually"}.items()
                            ],
                            mode=SelectSelectorMode.LIST,
                            translation_key="player",
                        )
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
            if error in (None, "limited") and self._confirm_mac:
                self._after_confirm_mac = error or "pair"
                return await self.async_step_confirm_typed_mac()
            if error is None:
                return await self.async_step_pair()
            if error == "limited":
                return await self.async_step_limited()
            errors["base"] = error
        return self._show_manual(errors)

    async def async_step_confirm_typed_mac(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the typed MAC the way it will be stored, then carry on."""
        if user_input is None:
            return self.async_show_form(
                step_id="confirm_typed_mac",
                data_schema=vol.Schema({}),
                description_placeholders={"mac": self._mac or ""},
            )
        if self._after_confirm_mac == "limited":
            return await self.async_step_limited()
        return await self.async_step_pair()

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

        await self._async_identify(mac)
        entry = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, self.unique_id)
        if entry is not None:
            # Known player: follow its address if auto discovery is on for it.
            if entry.options.get(CONF_AUTO_DISCOVERY, True):
                self._abort_if_unique_id_configured(updates={CONF_HOST: host})
            return self.async_abort(reason="already_configured")

        self._client = client
        self._host = host
        self._mac = mac
        descriptor = await client.get_descriptor()
        self._model = descriptor["model"]
        self._player_name = discovery_info.upnp.get(ATTR_UPNP_FRIENDLY_NAME) or descriptor["name"]
        self._found_name = self._player_name or self._model or DEFAULT_NAME
        self.context["title_placeholders"] = {"name": self._found_name}
        return await self.async_step_confirm()

    async def async_step_dhcp(
        self, discovery_info: DhcpServiceInfo
    ) -> ConfigFlowResult:
        """A configured player's network card showed up, perhaps at a new address.

        This is how a limited-mode player is followed: it does not answer the control ports, so
        async_step_ssdp cannot recognise it. It never offers to add a new player.
        """
        mac = normalize_mac(
            ":".join(discovery_info.macaddress[i : i + 2] for i in range(0, 12, 2))
        )
        for entry in self._async_current_entries(include_ignore=False):
            if (
                entry.data.get(CONF_LIMITED)
                and mac in (entry.unique_id, entry.data.get(CONF_MAC))
                and entry.options.get(CONF_AUTO_DISCOVERY, True)
                and entry.data[CONF_HOST] != discovery_info.ip
            ):
                await self.async_set_unique_id(entry.unique_id)
                self._abort_if_unique_id_configured(updates={CONF_HOST: discovery_info.ip})
        return self.async_abort(reason="already_configured")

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
                return await self.async_step_quick_start()
        elif user_input.get("skip_pairing"):
            return await self.async_step_skip_pairing()
        elif not user_input.get(CONF_PIN, "").strip():
            errors["base"] = "pin_required"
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
                    return await self.async_step_quick_start()
                errors["base"] = "invalid_auth"
                try:
                    # A wrong PIN needs a fresh one: restart registration.
                    await self._client.begin_pairing(CLIENT_NAME)
                except SonyBdpError:
                    errors["base"] = "cannot_connect"
        return self.async_show_form(
            step_id="pair",
            data_schema=PAIR_SCHEMA,
            errors=errors,
            description_placeholders={"diagnostic": "", "reason": ""},
        )

    async def async_step_skip_pairing(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The person chose not to pair: warn clearly, then set up limited mode."""
        assert self._client is not None
        errors: dict[str, str] = {}
        if user_input is None:
            try:
                dial = await self._client.get_dial_info()
            except SonyBdpError:
                dial = None
            if dial is None:
                return self.async_show_form(
                    step_id="pair",
                    data_schema=PAIR_SCHEMA,
                    errors={"base": "skip_unavailable"},
                    description_placeholders={"diagnostic": "", "reason": ""},
                )
            self._limited = True
            self._skipped = True
        elif user_input.get("understand"):
            return await self.async_step_quick_start()
        else:
            errors["base"] = "limited_confirm"
        return self.async_show_form(
            step_id="skip_pairing",
            data_schema=vol.Schema({vol.Required("understand", default=False): bool}),
            errors=errors,
            description_placeholders={
                "name": self._player_name or self._model or DEFAULT_NAME,
            },
        )

    async def async_step_limited(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The player cannot be paired but its app launcher answers: explain the limits first."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get("understand"):
                return await self.async_step_quick_start()
            errors["base"] = "limited_confirm"
        return self.async_show_form(
            step_id="limited",
            data_schema=vol.Schema({vol.Required("understand", default=False): bool}),
            errors=errors,
            description_placeholders={
                "name": self._player_name or self._model or DEFAULT_NAME,
                "host": self._host,
            },
        )

    async def async_step_quick_start(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Last step of every setup: the integration cannot read this setting from the player."""
        if user_input is None:
            return self.async_show_form(
                step_id="quick_start",
                data_schema=vol.Schema({vol.Required(CONF_QUICK_START, default=False): bool}),
                description_placeholders={
                    "name": self._player_name or self._model or DEFAULT_NAME
                },
            )
        return self._create_entry(user_input[CONF_QUICK_START])

    def _create_entry(self, quick_start: bool) -> ConfigFlowResult:
        assert self._client is not None
        data: dict[str, Any] = {
            CONF_HOST: self._host,
            CONF_CLIENT_ID: self._client.client_id,
            CONF_PIN: self._client.pin,  # None when the player did not ask for one
            CONF_MAC: self._mac,
            CONF_MODEL: self._model,
            CONF_GENERATION: self._generation,
        }
        if self._limited:
            data = {
                CONF_HOST: self._host,
                CONF_MAC: self._mac,
                CONF_MODEL: self._model,
                CONF_LIMITED: True,
            }
            if self._skipped:
                data[CONF_SKIPPED] = True
        return self.async_create_entry(
            title=self._player_name or self._model or DEFAULT_NAME,
            data=data,
            options={CONF_AUTO_DISCOVERY: self._auto_discovery, CONF_QUICK_START: quick_start},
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
            description_placeholders={"diagnostic": "", "reason": ""},
        )

    # --------------------------------------------------------------- reconfigure

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        if entry.data.get(CONF_LIMITED):
            # A limited player can also be paired now, e.g. after the network settings were fixed.
            return self.async_show_menu(
                step_id="reconfigure",
                menu_options=["reconfigure_address", "reconfigure_pair"],
            )
        return await self.async_step_reconfigure_address(user_input)

    async def async_step_reconfigure_address(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            client = SonyBdpClient(
                async_get_clientsession(self.hass), host, entry.data.get(CONF_CLIENT_ID) or "limited"
            )
            if entry.data.get(CONF_LIMITED):
                # No pairing in limited mode: the app launcher is the only thing to check.
                try:
                    dial = await client.get_dial_info()
                except SonyBdpError as err:
                    errors["base"] = await self._async_classify(client, err)
                else:
                    result = self._async_move_to(entry, host, dial["mac"])
                    if result is not None:
                        return result
                    errors["base"] = "wrong_device"
            else:
                try:
                    info = await self._probe_system_info(client)
                except SonyBdpError as err:
                    errors["base"] = await self._async_classify(client, err)
                else:
                    result = self._async_move_to(entry, host, info["mac"])
                    if result is not None:
                        return result
                    errors["base"] = "wrong_device"
        return self.async_show_form(
            step_id="reconfigure_address",
            data_schema=vol.Schema(
                {vol.Required(CONF_HOST, default=entry.data[CONF_HOST]): str}
            ),
            errors=errors,
            description_placeholders=self._placeholders,
        )

    def _async_move_to(
        self, entry: ConfigEntry, host: str, mac: str | None
    ) -> ConfigFlowResult | None:
        """Point the entry at the player found at host. None: it is another configured player."""
        other = self._entry_using(mac)
        if other is not None and other.entry_id != entry.entry_id:
            return None
        if mac and mac not in (entry.unique_id, entry.data.get(CONF_MAC)):
            # Another network connection of the same player, or a different player: ask.
            self._new_address = (host, mac)
            return self._show_confirm_mac(entry)
        return self._save_address(entry, host, mac)

    def _save_address(self, entry: ConfigEntry, host: str, mac: str | None) -> ConfigFlowResult:
        updates = {CONF_HOST: host}
        if mac:
            updates[CONF_MAC] = mac  # what Wake-on-LAN has to use from here on
            # A pending "new player" card for this address is this player.
            for flow in self._async_in_progress(include_uninitialized=True):
                context = flow["context"]
                if context.get("unique_id") == mac and context.get("source") == config_entries.SOURCE_SSDP:
                    self.hass.config_entries.flow.async_abort(flow["flow_id"])
        return self.async_update_reload_and_abort(entry, data_updates=updates)

    def _show_confirm_mac(
        self, entry: ConfigEntry, errors: dict[str, str] | None = None
    ) -> ConfigFlowResult:
        host, mac = self._new_address
        return self.async_show_form(
            step_id="reconfigure_confirm_mac",
            data_schema=vol.Schema({vol.Required("same_player", default=False): bool}),
            errors=errors or {},
            description_placeholders={"name": entry.title, "host": host, "mac": mac},
        )

    async def async_step_reconfigure_confirm_mac(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        if user_input is None or not user_input.get("same_player"):
            return self._show_confirm_mac(entry, {"base": "same_player_confirm"})
        return self._save_address(entry, *self._new_address)

    async def async_step_reconfigure_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pair a player that was set up in limited mode and switch it to full control."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if self._client is None:
            self._client = SonyBdpClient(
                async_get_clientsession(self.hass),
                entry.data[CONF_HOST],
                f"homeassistant-{uuid.uuid4().hex[:12]}",
            )
        client = self._client
        if user_input is None:
            try:
                needs_pin = await client.begin_pairing(CLIENT_NAME)
            except SonyBdpBusyError:
                return self.async_abort(reason="busy")
            except SonyBdpError:
                return self.async_abort(reason="pairing_unavailable")
            if not needs_pin:
                return self._finish_full_control(entry, None)
        else:
            try:
                paired = await client.complete_pairing(user_input[CONF_PIN].strip(), CLIENT_NAME)
            except SonyBdpBusyError:
                errors["base"] = "busy"
            except SonyBdpError:
                errors["base"] = "cannot_connect"
            else:
                if paired:
                    return self._finish_full_control(entry, client.pin)
                errors["base"] = "invalid_auth"
                try:
                    await client.begin_pairing(CLIENT_NAME)
                except SonyBdpError:
                    errors["base"] = "cannot_connect"
        return self.async_show_form(
            step_id="reconfigure_pair",
            data_schema=PIN_SCHEMA,
            errors=errors,
            description_placeholders={"diagnostic": "", "reason": ""},
        )

    def _finish_full_control(self, entry: ConfigEntry, pin: str | None) -> ConfigFlowResult:
        assert self._client is not None
        data = {
            k: v for k, v in entry.data.items() if k not in (CONF_LIMITED, CONF_SKIPPED)
        }
        data[CONF_CLIENT_ID] = self._client.client_id
        data[CONF_PIN] = pin
        return self.async_update_reload_and_abort(
            entry, data=data, reason="paired_full_control"
        )


# Any positive number of seconds is accepted; the recommended minimums are
# advice only (see the option descriptions) and a warning is logged below them.
_interval_validator = vol.All(vol.Coerce(float), vol.Range(min=0, min_included=False))


def _parse_command_names(text: str) -> tuple[list[str], list[str]]:
    """Split typed button names: (built-in names as the integration spells them, names it does not have)."""
    known = {name.casefold(): name for name in IRCC_CODES}
    names: list[str] = []
    unknown: list[str] = []
    for word in text.replace(",", " ").split():
        name = known.get(word.casefold())
        if name is None:
            unknown.append(word)
        elif name not in names:
            names.append(name)
    return names, unknown


class SonyBdpOptionsFlow(OptionsFlowBase):
    """Polling interval and auto discovery."""

    _flat: dict[str, Any]

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            # The advanced settings are shown in a collapsible section but stored flat, like the others.
            flat = {k: v for k, v in user_input.items() if k != "advanced"}
            advanced = dict(user_input.get("advanced", {}))
            scan = advanced.pop("scan_commands", False)  # one-shot actions, never stored
            listing = advanced.pop("list_commands", False)
            typed = advanced.pop(CONF_ALWAYS_SEND, "")
            names, unknown = _parse_command_names(typed)
            if unknown:
                return self.async_show_form(
                    step_id="init",
                    data_schema=self._schema(typed),
                    errors={"base": "unknown_command_names"},
                    description_placeholders={"names": ", ".join(unknown)},
                )
            flat.update(advanced)
            if names:
                flat[CONF_ALWAYS_SEND] = names
            if not (scan or listing):
                return self.async_create_entry(data=flat)
            found = await async_scan_remote_commands(self.hass, self.config_entry)
            if found is None:
                return self.async_show_form(
                    step_id="init",
                    data_schema=self._schema(),
                    errors={"base": "scan_failed"},
                )
            self._flat = flat
            if listing:
                coordinator = self.config_entry.runtime_data
                names = sorted(coordinator.player_commands, key=str.casefold)
                added = [n for n in names if n.casefold() in coordinator.extra_commands]
                return self.async_show_form(
                    step_id="list_commands",
                    data_schema=vol.Schema({}),
                    description_placeholders={
                        "count": str(len(names)),
                        "commands": ", ".join(names) or "-",
                        "added": ", ".join(added) or "-",
                    },
                )
            return self.async_show_form(
                step_id="scan_found" if found else "scan_none",
                data_schema=vol.Schema({}),
                description_placeholders={"count": str(found)},
            )
        return self.async_show_form(step_id="init", data_schema=self._schema())

    async def async_step_list_commands(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_create_entry(data=self._flat)

    async def async_step_scan_none(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_create_entry(data=self._flat)

    async def async_step_scan_found(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_create_entry(data=self._flat)

    def _schema(self, typed: str | None = None) -> vol.Schema:
        """typed: what is in the button name box, to show it again after an error."""
        options = self.config_entry.options
        options_limited = bool(self.config_entry.data.get(CONF_LIMITED))
        return vol.Schema(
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
                    vol.Required(
                        CONF_QUICK_START,
                        default=options.get(CONF_QUICK_START, False),
                    ): bool,
                    vol.Required("advanced"): section(
                        vol.Schema(
                            {
                                vol.Required(
                                    CONF_SHOW_DIAGNOSTICS,
                                    default=options.get(CONF_SHOW_DIAGNOSTICS, False),
                                ): bool,
                                vol.Required(
                                    CONF_APP_SCAN_INTERVAL,
                                    default=options.get(
                                        CONF_APP_SCAN_INTERVAL, DEFAULT_APP_SCAN_INTERVAL
                                    ),
                                ): vol.All(vol.Coerce(int), vol.Range(min=0, max=3600)),
                                **(
                                    {}
                                    if options_limited
                                    else {
                                        vol.Required("scan_commands", default=False): bool,
                                        vol.Required("list_commands", default=False): bool,
                                        vol.Optional(
                                            CONF_ALWAYS_SEND,
                                            description={
                                                "suggested_value": ", ".join(options.get(CONF_ALWAYS_SEND, []))
                                                if typed is None
                                                else typed
                                            },
                                        ): str,
                                    }
                                ),
                            }
                        ),
                        {"collapsed": True},
                    ),
                }
        )
