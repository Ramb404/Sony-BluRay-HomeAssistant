"""Integration tests: real client + real coordinator against the simulated player."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.config_entries import SOURCE_DHCP, SOURCE_SSDP, SOURCE_USER, ConfigEntryState
from homeassistant.components.device_automation import (
    DeviceAutomationType,
    async_get_device_automations,
)
from homeassistant.const import CONF_HOST, CONF_TYPE
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo

from custom_components.sony_ubp import trigger
from custom_components.sony_ubp.config_flow import MANUAL_CHOICE
from custom_components.sony_ubp.client import (
    InvalidVideoError,
    SonyBdpConnectionError,
    parse_youtube_command,
    youtube_payload,
    youtube_video_id,
)
from custom_components.sony_ubp.const import (
    CONF_LIMITED,
    CONF_AUTO_DISCOVERY,
    CONF_CLIENT_ID,
    CONF_GENERATION,
    CONF_MAC,
    CONF_MODEL,
    CONF_PIN,
    CONF_QUICK_START,
    CONF_SCAN_INTERVAL,
    CONF_SCAN_INTERVAL_OFF,
    CONF_APP_SCAN_INTERVAL,
    CONF_SCAN_INTERVAL_ON,
    CONF_SHOW_DIAGNOSTICS,
    DOMAIN,
    EVENT_PLAYER,
    IRCC_CODES,
    IRCC_SSDP_ST,
)
from custom_components.sony_ubp.diagnostics import async_get_config_entry_diagnostics

from .ha_helpers import MockConfigEntry, async_fire_time_changed, async_mock_service
from .mock_player import DVD, UHD, MockPlayer

MAC = "aa:bb:cc:dd:ee:ff"


def make_entry(
    pin: str = "1234", host: str = "127.0.0.1", options: dict | None = None
) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="UBP-X700",
        unique_id=MAC,
        minor_version=2,
        options=options or {},
        data={
            CONF_HOST: host,
            CONF_CLIENT_ID: "test-client",
            CONF_PIN: pin,
            CONF_MAC: MAC,
            CONF_MODEL: "UBP-X700",
        },
    )


@pytest.fixture
async def setup(hass: HomeAssistant, mock_player: MockPlayer):
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.fixture
async def setup_diag(hass: HomeAssistant, mock_player: MockPlayer):
    entry = make_entry(options={CONF_SHOW_DIAGNOSTICS: True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def entity_id(hass: HomeAssistant, platform: str, key: str) -> str:
    found = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{MAC}_{key}")
    assert found is not None, f"{platform} {key} missing"
    return found


def find_device(hass: HomeAssistant):
    """The player's device (the lookup changed in newer Home Assistant versions)."""
    (entry,) = hass.config_entries.async_entries(DOMAIN)
    registry = dr.async_get(hass)
    if hasattr(registry, "async_get_device_by_identifier"):
        return registry.async_get_device_by_identifier((DOMAIN, MAC), entry.entry_id)
    return registry.async_get_device(identifiers={(DOMAIN, MAC)})


def set_options(hass: HomeAssistant, entry, options) -> None:
    """Change options and reload, as the options and repair flows do."""
    hass.config_entries.async_update_entry(entry, options=options)
    if hasattr(config_entries, "OptionsFlowWithReload") and entry.state is ConfigEntryState.LOADED:
        hass.config_entries.async_schedule_reload(entry.entry_id)


async def refresh(hass: HomeAssistant, entry) -> None:
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def refresh_until_off(hass: HomeAssistant, entry) -> None:
    """A player that was on is only shown as off after two unanswered polls."""
    await refresh(hass, entry)
    await refresh(hass, entry)


# ----------------------------------------------------------------- config flow


def ssdp_info(host: str = "127.0.0.1") -> SsdpServiceInfo:
    return SsdpServiceInfo(
        ssdp_usn="uuid:00000003-0000-1010-8000-aabbccddeeff::urn:schemas-sony-com:service:IRCC:1",
        ssdp_st=IRCC_SSDP_ST,
        ssdp_location=f"http://{host}:50001/Ircc.xml",
        upnp={"friendlyName": "Family Room UHD Blu Ray", "modelName": "Blu-ray Disc Player"},
    )


def patch_ssdp_cache(infos):
    return patch(
        "custom_components.sony_ubp.config_flow.ssdp.async_get_discovery_info_by_st",
        new=AsyncMock(return_value=infos),
    )


async def finish_pairing(hass: HomeAssistant, flow_id: str):
    """Enter a wrong PIN, then the right one, and return the final result."""
    result = await hass.config_entries.flow.async_configure(flow_id, {CONF_PIN: "0000"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    result = await hass.config_entries.flow.async_configure(flow_id, {CONF_PIN: "1234"})
    if result.get("step_id") == "quick_start":  # setup asks; pairing from Reconfigure does not
        return await answer_quick_start(hass, result)
    return result


async def answer_quick_start(hass: HomeAssistant, result, enabled: bool = False):
    """The last step of every setup."""
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "quick_start"
    return await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_QUICK_START: enabled})


async def unload_all(hass: HomeAssistant) -> None:
    for entry in hass.config_entries.async_entries(DOMAIN):
        await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_flow_with_discovery_off_asks_for_the_address(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    assert CONF_AUTO_DISCOVERY in result["data_schema"].schema

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AUTO_DISCOVERY: False}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "manual"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1"}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "pair"

    result = await finish_pairing(hass, result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Family Room UHD Blu Ray"  # the name the owner gave the player
    data = result["data"]
    assert data[CONF_HOST] == "127.0.0.1"
    assert data[CONF_PIN] == "1234"
    assert data[CONF_MAC] == MAC
    assert data[CONF_MODEL] == "UBP-X700"
    assert data[CONF_GENERATION] == "2017"
    assert data[CONF_CLIENT_ID].startswith("homeassistant-")
    assert result["options"] == {CONF_AUTO_DISCOVERY: False, CONF_QUICK_START: False}
    # New players start on the version that already has the diagnostic sensors switched off.
    created = hass.config_entries.async_get_known_entry(result["result"].entry_id)
    assert (created.version, created.minor_version) == (1, 2)
    assert hass.config_entries.async_entries(DOMAIN)[0].unique_id == MAC
    await unload_all(hass)


async def test_flow_with_discovery_on_lists_players(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    with patch_ssdp_cache([ssdp_info()]):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_AUTO_DISCOVERY: True}
        )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "discover"
    options = result["data_schema"].schema[CONF_HOST].config["options"]
    choices = {option["value"]: option["label"] for option in options}
    assert "127.0.0.1" in choices and MANUAL_CHOICE in choices
    assert "Family Room UHD Blu Ray" in choices["127.0.0.1"]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1"}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "pair"
    result = await finish_pairing(hass, result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"] == {CONF_AUTO_DISCOVERY: True, CONF_QUICK_START: False}
    await unload_all(hass)


async def test_flow_discovery_can_fall_back_to_manual(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    with patch_ssdp_cache([ssdp_info()]):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_AUTO_DISCOVERY: True}
        )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: MANUAL_CHOICE}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "manual"
    assert result["errors"] == {}


async def test_flow_discovery_nothing_found_goes_to_manual(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    with patch_ssdp_cache([]):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_AUTO_DISCOVERY: True}
        )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "manual"
    assert result["errors"] == {"base": "none_found"}


async def test_flow_discovery_ignores_things_that_are_not_players(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    mock_player.on = False  # e.g. a TV that speaks IRCC but not the BDP protocol
    with patch_ssdp_cache([ssdp_info()]):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_AUTO_DISCOVERY: True}
        )
    assert result["step_id"] == "manual" and result["errors"] == {"base": "none_found"}


async def test_flow_manual_player_off(hass: HomeAssistant, mock_player: MockPlayer) -> None:
    mock_player.on = False
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AUTO_DISCOVERY: False}
    )
    from custom_components.sony_ubp.client import SonyBdpClient

    with patch.object(SonyBdpClient, "probe_ports", AsyncMock(return_value={50002: "timeout"})):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "127.0.0.1"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_flow_manual_duplicate(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AUTO_DISCOVERY: False}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_ssdp_new_player_is_offered_and_paired(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_SSDP}, data=ssdp_info()
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "confirm"
    assert result["description_placeholders"]["host"] == "127.0.0.1"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "pair"
    result = await finish_pairing(hass, result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Family Room UHD Blu Ray"
    assert result["options"] == {CONF_AUTO_DISCOVERY: True, CONF_QUICK_START: False}
    await unload_all(hass)


async def test_ssdp_from_something_that_is_not_a_player(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    mock_player.on = False
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_SSDP}, data=ssdp_info()
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "not_supported"


async def test_ssdp_updates_address_when_discovery_is_on(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    entry = make_entry(host="127.0.0.2", options={CONF_AUTO_DISCOVERY: True})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_SSDP}, data=ssdp_info("127.0.0.1")
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    await hass.async_block_till_done()
    assert entry.data[CONF_HOST] == "127.0.0.1"
    await unload_all(hass)


async def test_ssdp_leaves_address_alone_when_discovery_is_off(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    entry = make_entry(host="127.0.0.2", options={CONF_AUTO_DISCOVERY: False})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_SSDP}, data=ssdp_info("127.0.0.1")
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    await hass.async_block_till_done()
    assert entry.data[CONF_HOST] == "127.0.0.2"
    await unload_all(hass)


async def test_options_flow_toggles_discovery(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    result = await hass.config_entries.options.async_init(setup.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert CONF_AUTO_DISCOVERY in result["data_schema"].schema

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_SCAN_INTERVAL_ON: 20,
            CONF_SCAN_INTERVAL_OFF: 60,
            CONF_AUTO_DISCOVERY: False,
            "advanced": {CONF_APP_SCAN_INTERVAL: 90, CONF_SHOW_DIAGNOSTICS: True},
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert setup.options == {
        CONF_SCAN_INTERVAL_ON: 20,
        CONF_SCAN_INTERVAL_OFF: 60,
        CONF_AUTO_DISCOVERY: False,
        CONF_QUICK_START: False,
        CONF_SHOW_DIAGNOSTICS: True,  # entered in Advanced, stored flat
        CONF_APP_SCAN_INTERVAL: 90,  # stored flat although it is entered in the Advanced section
    }


async def test_options_flow_accepts_values_below_the_recommendation(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    result = await hass.config_entries.options.async_init(setup.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_SCAN_INTERVAL_ON: 1,
            CONF_SCAN_INTERVAL_OFF: 2,
            CONF_AUTO_DISCOVERY: True,
            "advanced": {CONF_APP_SCAN_INTERVAL: 60},
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert setup.options[CONF_SCAN_INTERVAL_ON] == 1
    assert setup.options[CONF_SCAN_INTERVAL_OFF] == 2


async def test_options_flow_rejects_zero(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    result = await hass.config_entries.options.async_init(setup.entry_id)
    with pytest.raises(Exception):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {CONF_SCAN_INTERVAL_ON: 0, CONF_SCAN_INTERVAL_OFF: 30, CONF_AUTO_DISCOVERY: True},
        )


# ------------------------------------------------------------ poll intervals


async def test_interval_follows_power_state(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    entry = make_entry(options={CONF_SCAN_INTERVAL_ON: 7, CONF_SCAN_INTERVAL_OFF: 42})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data

    await coordinator.async_refresh()
    assert coordinator.update_interval.total_seconds() == 7

    mock_player.on = False
    await coordinator.async_refresh()
    assert coordinator.update_interval.total_seconds() == 7  # one miss: not off yet
    await coordinator.async_refresh()
    assert coordinator.update_interval.total_seconds() == 42

    mock_player.on = True
    await coordinator.async_refresh()
    assert coordinator.update_interval.total_seconds() == 7

    coordinator.boost()
    assert coordinator.update_interval.total_seconds() == 5
    await unload_all(hass)


async def test_old_single_interval_is_used_as_the_on_interval(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    entry = make_entry(options={CONF_SCAN_INTERVAL: 17})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    await coordinator.async_refresh()
    assert coordinator.update_interval.total_seconds() == 17
    mock_player.on = False
    await coordinator.async_refresh()
    await coordinator.async_refresh()
    assert coordinator.update_interval.total_seconds() == 30  # default for off
    await unload_all(hass)


# ---------------------------------------------------------------- entity names


async def test_entity_names_in_english(hass: HomeAssistant, mock_player: MockPlayer, setup_diag) -> None:
    for platform, key, name in (
        ("binary_sensor", "power", "Power"),
        ("sensor", "disc_format", "Disc format"),
        ("sensor", "state", "Activity"),
        ("button", "eject", "Eject"),
        ("remote", "remote", "Remote"),
    ):
        state = hass.states.get(entity_id(hass, platform, key))
        assert state.attributes["friendly_name"] == f"UBP-X700 {name}"


async def test_entity_names_follow_the_language(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    hass.config.language = "de"
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(entity_id(hass, "sensor", "disc_format"))
    assert state.attributes["friendly_name"] == "UBP-X700 Disc-Format"
    for key, name in (("home", "Home"), ("top_menu", "Top-Menü")):
        state = hass.states.get(entity_id(hass, "button", key))
        assert state.attributes["friendly_name"] == f"UBP-X700 {name}"
    await hass.config_entries.async_unload(entry.entry_id)


# ------------------------------------------------------------------- app detection

NETFLIX = "com.sony.iptv.type.NRDP"


@pytest.mark.parametrize("limited", [False, True])
async def test_app_open_at_startup_is_found_after_setup_without_an_event(
    hass: HomeAssistant, mock_player: MockPlayer, limited: bool
) -> None:
    mock_player.app_states[NETFLIX] = "running"
    events: list[str] = []
    hass.bus.async_listen(EVENT_PLAYER, callback(lambda e: events.append(e.data["type"])))
    entry = make_entry()
    entry.add_to_hass(hass)
    if limited:
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_LIMITED: True})
    seen_at_first_poll = []
    real_forward = hass.config_entries.async_forward_entry_setups

    async def forward(config_entry, platforms):
        seen_at_first_poll.append((config_entry.runtime_data.data.app, list(mock_player.dial_requests)))
        await real_forward(config_entry, platforms)

    with patch.object(hass.config_entries, "async_forward_entry_setups", forward):
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    try:
        # Setup itself asked about the video player only; the other apps came afterwards.
        app, requests = seen_at_first_poll[0]
        assert app is None and NETFLIX not in requests
        coordinator = entry.runtime_data
        assert coordinator.data.app == "Netflix"
        assert events == []

        # Closing and reopening it is a real change and is reported.
        mock_player.app_states[NETFLIX] = "stopped"
        await refresh(hass, entry)
        coordinator._last_app_scan = None
        mock_player.app_states[NETFLIX] = "running"
        await refresh(hass, entry)
        assert events == ["content_stopped", "content_started"]
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def test_a_missed_poll_does_not_lose_an_open_app(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    from custom_components.sony_ubp.client import SonyBdpClient

    mock_player.app_states[NETFLIX] = "running"
    events: list[str] = []
    hass.bus.async_listen(EVENT_PLAYER, callback(lambda e: events.append(e.data["type"])))
    entry = make_entry()
    entry.add_to_hass(hass)
    real = SonyBdpClient.get_status
    polls = []

    async def busy_on_the_second_poll(client):
        polls.append(1)
        if len(polls) == 2:  # the poll that was going to look for open apps
            raise SonyBdpConnectionError("busy")
        return await real(client)

    with patch.object(SonyBdpClient, "get_status", busy_on_the_second_poll):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        coordinator = entry.runtime_data
        assert len(polls) == 2 and coordinator.first_scan_pending
        await refresh(hass, entry)
    assert coordinator.data.app == "Netflix"
    assert events == []  # it was already open: nothing has just started

    # A miss while the app is known changes nothing either.
    mock_player.on = False
    await refresh(hass, entry)
    mock_player.on = True
    await refresh(hass, entry)
    assert coordinator.data.app == "Netflix"
    assert events == []
    await unload_all(hass)


async def test_open_apps_are_found_gently(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    coordinator = setup.runtime_data
    player = entity_id(hass, "media_player", "media_player")
    events: list[str] = []
    hass.bus.async_listen(EVENT_PLAYER, lambda e: events.append(e.data["type"]))

    # Nothing open: the media player is idle.
    assert hass.states.get(player).state == "idle"

    # An app opens. It is found at the next scan, and the player counts as playing.
    mock_player.app_states[NETFLIX] = "running"
    coordinator._last_app_scan = None
    await refresh(hass, setup)
    state = hass.states.get(player)
    assert state.state == "playing"
    assert state.attributes["source"] == "Netflix"
    assert state.attributes["media_title"] == "Netflix"
    assert events == ["content_started"]

    # While it is open only that app is checked, on every normal poll.
    mock_player.dial_requests.clear()
    await refresh(hass, setup)
    assert sorted(mock_player.dial_requests) == sorted(["com.sony.videoplayer", NETFLIX])

    # It closes: back to idle, and the other apps are not asked about right away.
    mock_player.app_states.clear()
    mock_player.dial_requests.clear()
    await refresh(hass, setup)
    assert hass.states.get(player).state == "idle"
    assert events == ["content_started", "content_stopped"]
    await refresh(hass, setup)
    assert set(mock_player.dial_requests) == {"com.sony.videoplayer", NETFLIX}

    # They are asked about again once the interval has passed.
    mock_player.dial_requests.clear()
    coordinator._last_app_scan = None
    await refresh(hass, setup)
    assert "com.sony.iptv.type.ytleanback" in mock_player.dial_requests


async def test_apps_are_not_scanned_while_a_disc_plays(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    coordinator = setup.runtime_data
    mock_player.viewing = True
    mock_player.disc = UHD
    mock_player.app_states[NETFLIX] = "running"
    coordinator._last_app_scan = None
    mock_player.dial_requests.clear()
    await refresh(hass, setup)
    assert mock_player.dial_requests == ["com.sony.videoplayer"]
    assert coordinator.data.app is None


async def test_app_detection_can_be_turned_off(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    coordinator = setup.runtime_data
    coordinator.app_scan_interval = 0
    mock_player.app_states[NETFLIX] = "running"
    coordinator._last_app_scan = None
    mock_player.dial_requests.clear()
    await refresh(hass, setup)
    assert mock_player.dial_requests == ["com.sony.videoplayer"]
    assert hass.states.get(entity_id(hass, "media_player", "media_player")).state == "idle"


async def test_same_named_services_are_all_listed_as_sources(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    sources = hass.states.get(entity_id(hass, "media_player", "media_player")).attributes["source_list"]
    assert "Netflix" in sources
    dead = [s for s in sources if "terminated" in s]
    assert len(dead) == 2  # same name, told apart by their ids
    assert len(set(dead)) == 2


# --------------------------------------------------------------------- events


async def test_player_events_fire_on_changes(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    seen: list[tuple[str, str]] = []

    @callback
    def record(event) -> None:
        seen.append((event.data["type"], event.data.get("disc_format", "")))

    hass.bus.async_listen(EVENT_PLAYER, record)

    # Nothing is reported for the state the player was already in.
    await refresh(hass, setup)
    assert seen == []

    mock_player.disc = UHD
    await refresh(hass, setup)
    assert seen == [("disc_inserted", "UHD BD-ROM")]

    mock_player.viewing = True
    mock_player.dial = "running"
    await refresh(hass, setup)
    assert seen[-1][0] == "content_started"

    mock_player.viewing = False
    mock_player.dial = "stopped"
    await refresh(hass, setup)
    assert seen[-1][0] == "content_stopped"

    # Swapping discs reports the old one leaving and the new one arriving, in order.
    seen.clear()
    mock_player.disc = DVD
    await refresh(hass, setup)
    assert seen == [("disc_removed", "UHD BD-ROM"), ("disc_inserted", "DVD VIDEO")]

    # Powering off reports only the power change, not the disc going away.
    seen.clear()
    mock_player.on = False
    await refresh(hass, setup)
    assert seen == []
    await refresh(hass, setup)
    assert seen == [("power_off", "")]

    mock_player.on = True
    await refresh(hass, setup)
    assert seen == [("power_off", ""), ("power_on", "")]


async def test_device_triggers_are_listed_and_work(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    device = find_device(hass)
    assert device is not None

    triggers = await async_get_device_automations(
        hass, DeviceAutomationType.TRIGGER, [device.id]
    )
    assert {t[CONF_TYPE] for t in triggers[device.id]} >= {
        "power_on",
        "power_off",
        "disc_inserted",
        "disc_removed",
        "content_started",
        "content_stopped",
    }

    calls = async_mock_service(hass, "test", "automation")
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "trigger": {
                    "platform": "device",
                    "domain": DOMAIN,
                    "device_id": device.id,
                    "type": "disc_inserted",
                },
                "action": {"service": "test.automation"},
            }
        },
    )
    mock_player.disc = UHD
    await refresh(hass, setup)
    await hass.async_block_till_done()
    assert len(calls) == 1


async def media_player_triggers(hass: HomeAssistant):
    from homeassistant.components.media_player.trigger import async_get_triggers

    return await async_get_triggers(hass)


@pytest.mark.skipif(not trigger.SUPPORTED, reason="needs the newer trigger API")
async def test_triggers_offered_on_the_existing_entities(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    device_id = find_device(hass).id
    calls = async_mock_service(hass, "test", "automation")
    keys = [
        f"{DOMAIN}.disc_inserted",
        f"{DOMAIN}.disc_removed",
    ]
    # Home Assistant's own media player triggers; some arrived later than the trigger API.
    offered = {f"media_player.{name}" for name in await media_player_triggers(hass)}
    if "media_player.started_playing" not in offered:
        offered = set()  # the earlier versions of these also need options; only ours are checked there
    keys += sorted(offered & {f"media_player.{n}" for n in ("turned_on", "turned_off", "started_playing", "stopped_playing")})
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "alias": key,
                    "triggers": {"trigger": key, "target": {"device_id": device_id}},
                    "actions": {"action": "test.automation", "data": {"key": key}},
                }
                for key in keys
            ]
        },
    )
    await hass.async_block_till_done()

    async def fired() -> list[str]:
        calls.clear()
        await refresh(hass, setup)
        await hass.async_block_till_done()
        return sorted(call.data["key"] for call in calls)

    def only(key: str) -> list[str]:
        return [key] if key in keys else []

    mock_player.disc = UHD
    assert await fired() == [f"{DOMAIN}.disc_inserted"]
    mock_player.viewing = True
    assert await fired() == only("media_player.started_playing")
    mock_player.viewing = False
    assert await fired() == only("media_player.stopped_playing")
    mock_player.disc = None
    assert await fired() == [f"{DOMAIN}.disc_removed"]
    mock_player.on = False
    assert await fired() == []  # one unanswered poll changes nothing
    assert await fired() == only("media_player.turned_off")
    mock_player.on = True
    assert await fired() == only("media_player.turned_on")


# --------------------------------------------------------------------- state


async def test_one_unanswered_poll_keeps_the_player_on(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    mock_player.viewing = True
    await refresh(hass, setup)
    assert hass.states.get(mp).state == "playing"
    events = []
    hass.bus.async_listen(EVENT_PLAYER, callback(lambda event: events.append(event.data["type"])))

    for _ in range(2):  # a miss, then an answer: the count starts again each time
        mock_player.on = False
        await refresh(hass, setup)
        assert hass.states.get(mp).state == "playing"
        mock_player.on = True
        await refresh(hass, setup)
        assert hass.states.get(mp).state == "playing"
    assert events == []

    mock_player.on = False
    await refresh_until_off(hass, setup)
    assert hass.states.get(mp).state == "off"
    assert events == ["power_off"]


async def test_a_refused_connection_shows_off_at_once(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    from custom_components.sony_ubp.client import SonyBdpClient, SonyBdpRefusedError

    mp = entity_id(hass, "media_player", "media_player")
    with patch.object(
        SonyBdpClient, "get_status", AsyncMock(side_effect=SonyBdpRefusedError("refused"))
    ):
        await refresh(hass, setup)
    assert hass.states.get(mp).state == "off"


@pytest.mark.parametrize(("command", "state"), [("Power", "off"), ("Play", "idle")])
async def test_after_power_from_here_one_unanswered_poll_is_enough(
    hass: HomeAssistant, mock_player: MockPlayer, setup, command: str, state: str
) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    await setup.runtime_data.async_send(command)
    await hass.async_block_till_done()
    mock_player.on = False
    await refresh(hass, setup)
    assert hass.states.get(mp).state == state


async def test_turn_on_after_one_unanswered_poll_still_wakes(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    mock_player.on = False
    await refresh(hass, setup)
    with patch(
        "custom_components.sony_ubp.coordinator.async_send_magic_packet", new=AsyncMock()
    ) as wake:
        await hass.services.async_call("media_player", "turn_on", {"entity_id": mp}, blocking=True)
        wake.assert_awaited_once_with(MAC, "127.0.0.1")


@pytest.mark.parametrize(("back", "sent"), [(False, []), (True, [IRCC_CODES["Power"]])])
async def test_turn_off_after_one_unanswered_poll_looks_again_first(
    hass: HomeAssistant, mock_player: MockPlayer, setup, back: bool, sent: list[str]
) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    mock_player.on = False
    await refresh(hass, setup)
    mock_player.on = back
    await hass.services.async_call("media_player", "turn_off", {"entity_id": mp}, blocking=True)
    await hass.async_block_till_done()
    assert mock_player.ircc == sent


async def test_state_follows_player(hass: HomeAssistant, mock_player: MockPlayer, setup_diag) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    power = entity_id(hass, "binary_sensor", "power")
    disc_fmt = entity_id(hass, "sensor", "disc_format")
    activity = entity_id(hass, "sensor", "state")

    # On, at the home screen, no disc.
    assert hass.states.get(mp).state == "idle"
    assert hass.states.get(power).state == "on"
    assert hass.states.get(disc_fmt).state == "No disc"

    # Disc inserted, not yet entered.
    mock_player.disc = UHD
    await refresh(hass, setup_diag)
    assert hass.states.get(mp).state == "idle"
    assert hass.states.get(disc_fmt).state == "UHD BD-ROM"
    assert hass.states.get(mp).attributes["media_title"] == "Home"

    # Disc plays (viewing + DIAL both up).
    mock_player.viewing = True
    mock_player.dial = "running"
    await refresh(hass, setup_diag)
    state = hass.states.get(mp)
    assert state.state == "playing"
    assert state.attributes["media_title"] == "Blu-ray"
    assert state.attributes["source"] == "Video Player"
    assert "Netflix" in state.attributes["source_list"]
    assert hass.states.get(activity).state == "content"

    # DIAL alone is enough (viewing went missing in some firmware/quick-start states).
    mock_player.viewing = False
    await refresh(hass, setup_diag)
    assert hass.states.get(mp).state == "playing"

    # Back at home.
    mock_player.dial = "stopped"
    mock_player.disc = DVD
    await refresh(hass, setup_diag)
    assert hass.states.get(mp).state == "idle"

    # Powered off: still available, reads off.
    mock_player.on = False
    await refresh_until_off(hass, setup_diag)
    assert hass.states.get(mp).state == "off"
    assert hass.states.get(power).state == "off"
    assert hass.states.get(disc_fmt).state == "unavailable"


async def test_setup_succeeds_while_player_is_off(hass: HomeAssistant, mock_player: MockPlayer) -> None:
    mock_player.on = False
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get(entity_id(hass, "media_player", "media_player")).state == "off"
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_lost_pairing_starts_reauth(hass: HomeAssistant, mock_player: MockPlayer) -> None:
    entry = make_entry(pin="9999")  # player expects 1234
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == "reauth" for f in flows)

    # Finish the reauth flow with the right PIN.
    flow = next(f for f in flows if f["context"]["source"] == "reauth")
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {CONF_PIN: "1234"})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.data[CONF_PIN] == "1234"
    assert entry.state is ConfigEntryState.LOADED
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


# ------------------------------------------------------------------ commands


async def test_transport_buttons(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    for service, button in (
        ("media_play", "Play"),
        ("media_pause", "Pause"),
        ("media_stop", "Stop"),
        ("media_next_track", "Next"),
        ("media_previous_track", "Prev"),
    ):
        mock_player.ircc.clear()
        await hass.services.async_call(
            "media_player", service, {"entity_id": mp}, blocking=True
        )
        assert mock_player.ircc == [IRCC_CODES[button]], service


async def test_turn_off_sends_power_when_up(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    await hass.services.async_call("media_player", "turn_off", {"entity_id": mp}, blocking=True)
    assert mock_player.ircc == [IRCC_CODES["Power"]]


async def test_turn_off_ignored_when_already_off(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    mock_player.on = False
    await refresh_until_off(hass, setup)
    await hass.services.async_call("media_player", "turn_off", {"entity_id": mp}, blocking=True)
    assert mock_player.ircc == []


async def test_turn_on_wakes_once(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    mock_player.on = False
    await refresh_until_off(hass, setup)
    with patch(
        "custom_components.sony_ubp.coordinator.async_send_magic_packet", new=AsyncMock()
    ) as wake:
        for _ in range(3):
            await hass.services.async_call(
                "media_player", "turn_on", {"entity_id": mp}, blocking=True
            )
        wake.assert_awaited_once_with(MAC, "127.0.0.1")
    # Boosted polling after a wake.
    assert setup.runtime_data.update_interval.total_seconds() == 5


async def test_fast_polling_starts_at_turn_on(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    mock_player.on = False
    await refresh_until_off(hass, setup)
    with patch("custom_components.sony_ubp.coordinator.async_send_magic_packet", new=AsyncMock()):
        await hass.services.async_call("media_player", "turn_on", {"entity_id": mp}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)

    mock_player.on = True
    # Well before the 30 s "off" interval that was pending at the time of the turn-on.
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=7))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(mp).state != "off"


async def test_turn_on_noop_when_already_on(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    with patch(
        "custom_components.sony_ubp.coordinator.async_send_magic_packet", new=AsyncMock()
    ) as wake:
        await hass.services.async_call("media_player", "turn_on", {"entity_id": mp}, blocking=True)
        wake.assert_not_awaited()


async def test_remote_send_command(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    remote = entity_id(hass, "remote", "remote")
    await hass.services.async_call(
        "remote",
        "send_command",
        {"entity_id": remote, "command": ["Down", "confirm"], "delay_secs": 0},
        blocking=True,
    )
    assert mock_player.ircc == [IRCC_CODES["Down"], IRCC_CODES["Confirm"]]

    mock_player.ircc.clear()
    await hass.services.async_call(
        "remote",
        "send_command",
        {"entity_id": remote, "command": ["Num5"], "num_repeats": 3, "delay_secs": 0},
        blocking=True,
    )
    assert mock_player.ircc == [IRCC_CODES["Num5"]] * 3


async def test_remote_rejects_unknown_before_sending(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    remote = entity_id(hass, "remote", "remote")
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "remote",
            "send_command",
            {"entity_id": remote, "command": ["Play", "Bogus"], "delay_secs": 0},
            blocking=True,
        )
    assert mock_player.ircc == []  # nothing sent, even the valid first command


async def test_unlisted_buttons_are_held_back_except_playback_and_navigation(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    remote = entity_id(hass, "remote", "remote")
    coordinator = setup.runtime_data
    coordinator.player_commands = {"num1": IRCC_CODES["Num1"]}  # a player that lists only this

    async def send(*commands: str) -> None:
        await hass.services.async_call(
            "remote", "send_command", {"entity_id": remote, "command": list(commands), "delay_secs": 0}, blocking=True
        )

    await send("Up", "eject", "Num1", IRCC_CODES["Red"])
    assert mock_player.ircc == [IRCC_CODES[n] for n in ("Up", "Eject", "Num1", "Red")]

    mock_player.ircc.clear()
    for unlisted in ("Num2", "Netflix", "Power"):
        with pytest.raises(ServiceValidationError, match="does not list"):
            await send("Play", unlisted)
    assert mock_player.ircc == []  # nothing sent, not even the valid button before it

    await coordinator.async_power_off()  # turning off still works
    assert mock_player.ircc == [IRCC_CODES["Power"]]

    mock_player.ircc.clear()
    mock_player.on = True
    coordinator.player_commands = {}  # no list to go by
    await coordinator.async_refresh()
    await send("Num2")
    assert mock_player.ircc == [IRCC_CODES["Num2"]]


async def test_options_add_buttons_to_send_even_if_not_listed(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    mock_player.remote_commands = {"Play": IRCC_CODES["Play"]}
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    async def submit(flow_id: str, text: str | None):
        advanced = {CONF_APP_SCAN_INTERVAL: 60}
        if text is not None:
            advanced["always_send_commands"] = text
        return await hass.config_entries.options.async_configure(
            flow_id,
            {
                CONF_SCAN_INTERVAL_ON: 20,
                CONF_SCAN_INTERVAL_OFF: 60,
                CONF_AUTO_DISCOVERY: True,
                CONF_QUICK_START: False,
                "advanced": advanced,
            },
        )

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await submit(result["flow_id"], "Num1, Bogus")
    assert result["errors"] == {"base": "unknown_command_names"}
    assert result["description_placeholders"] == {"names": "Bogus"}

    result = await submit(result["flow_id"], "num1,netflix  Num1")
    assert result["data"]["always_send_commands"] == ["Num1", "Netflix"]
    await hass.async_block_till_done()
    remote = entity_id(hass, "remote", "remote")

    async def send(command: str) -> None:
        await hass.services.async_call(
            "remote", "send_command", {"entity_id": remote, "command": [command]}, blocking=True
        )

    await send("Num1")
    await send("Netflix")
    assert mock_player.ircc == [IRCC_CODES["Num1"], IRCC_CODES["Netflix"]]
    with pytest.raises(ServiceValidationError, match="does not list"):
        await send("Num2")

    # Emptying the box removes them again.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await submit(result["flow_id"], None)
    assert "always_send_commands" not in result["data"]
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError, match="does not list"):
        await send("Num1")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_commands_fail_cleanly_when_off(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    remote = entity_id(hass, "remote", "remote")
    mock_player.on = False
    await refresh_until_off(hass, setup)
    with pytest.raises(HomeAssistantError, match="off or not responding"):
        await hass.services.async_call(
            "remote", "send_command", {"entity_id": remote, "command": ["Play"]}, blocking=True
        )


async def test_select_source_launches_app(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    await hass.services.async_call(
        "media_player", "select_source", {"entity_id": mp, "source": "Netflix"}, blocking=True
    )
    assert mock_player.launched == ["com.sony.iptv.type.NRDP"]
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "media_player", "select_source", {"entity_id": mp, "source": "Nope"}, blocking=True
        )


async def test_play_youtube_video_command(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    remote = entity_id(hass, "remote", "remote")
    await hass.services.async_call(
        "remote",
        "send_command",
        {"entity_id": remote, "command": ["PlayYouTube:jNQXAC9IVRw"], "delay_secs": 0},
        blocking=True,
    )
    assert mock_player.launched == ["com.sony.iptv.type.ytleanback"]
    assert mock_player.launch_bodies == ["v=jNQXAC9IVRw"]

    # Mixed with buttons, in order; links and spaces are accepted, and the app starts last here.
    mock_player.launched.clear()
    mock_player.launch_bodies.clear()
    await hass.services.async_call(
        "remote",
        "send_command",
        {
            "entity_id": remote,
            "command": ["Home", "playyoutube https://youtu.be/jNQXAC9IVRw?t=3"],
            "delay_secs": 0,
        },
        blocking=True,
    )
    assert mock_player.ircc == [IRCC_CODES["Home"]]
    assert mock_player.launch_bodies == ["v=jNQXAC9IVRw&t=3"]


async def test_play_youtube_video_rejects_bad_input(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    remote = entity_id(hass, "remote", "remote")
    for bad in ("PlayYouTube", "PlayYouTube:", "PlayYouTube:not a video", "PlayYouTube:https://example.com/watch?v=jNQXAC9IVRw"):
        with pytest.raises(ServiceValidationError, match="YouTube"):
            await hass.services.async_call(
                "remote", "send_command", {"entity_id": remote, "command": ["Home", bad]}, blocking=True
            )
    # Nothing was sent, not even the valid button before the bad one.
    assert mock_player.ircc == []
    assert mock_player.launched == []


def test_youtube_payload_forms() -> None:
    vid, pl = "jNQXAC9IVRw", "PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI"
    cases = {
        vid: f"v={vid}",
        pl: f"list={pl}",
        f"https://www.youtube.com/playlist?list={pl}": f"list={pl}",
        f"https://www.youtube.com/playlist?list={pl}&index=3": f"list={pl}&index=3",
        f"https://www.youtube.com/watch?v={vid}&list={pl}": f"v={vid}&list={pl}",
        # index is ignored by the player when a video is given, so it is not sent.
        f"https://www.youtube.com/watch?v={vid}&list={pl}&index=2": f"v={vid}&list={pl}",
        f"https://youtu.be/{vid}?t=90": f"v={vid}&t=90",
        f"https://youtu.be/{vid}?t=1m30s": f"v={vid}&t=90",
        f"https://www.youtube.com/watch?v={vid}&t=10s": f"v={vid}&t=10",
        f"https://www.youtube.com/watch?v={vid}&start=5": f"v={vid}&t=5",
        # t has no effect on a playlist alone, so it is not sent.
        f"https://www.youtube.com/playlist?list={pl}&t=10": f"list={pl}",
        # Mixes are not built from an id; the video plays on its own.
        f"https://www.youtube.com/watch?v={vid}&list=RD{vid}": f"v={vid}",
    }
    for text, expected in cases.items():
        assert youtube_payload(text) == expected, text
    for bad in ("", "RD" + "a" * 20, "https://example.com/playlist?list=" + pl, "https://www.youtube.com/"):
        with pytest.raises(InvalidVideoError):
            youtube_payload(bad)


async def test_play_media_opens_youtube(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    pl = "PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI"
    await hass.services.async_call(
        "media_player",
        "play_media",
        {"entity_id": mp, "media_content_type": "youtube", "media_content_id": pl},
        blocking=True,
    )
    assert mock_player.launch_bodies == [f"list={pl}"]
    with pytest.raises(ServiceValidationError, match="media type"):
        await hass.services.async_call(
            "media_player",
            "play_media",
            {"entity_id": mp, "media_content_type": "music", "media_content_id": "x"},
            blocking=True,
        )


def test_youtube_video_id_forms() -> None:
    vid = "jNQXAC9IVRw"
    for text in (
        vid,
        f"https://www.youtube.com/watch?v={vid}",
        f"https://www.youtube.com/watch?v={vid}&t=10s&list=PLx",
        f"youtube.com/watch?v={vid}",
        f"https://m.youtube.com/watch?v={vid}",
        f"https://music.youtube.com/watch?v={vid}",
        f"https://youtu.be/{vid}",
        f"https://youtu.be/{vid}?si=abc",
        f"https://www.youtube.com/shorts/{vid}",
        f"https://www.youtube.com/embed/{vid}",
        f"https://www.youtube.com/live/{vid}",
    ):
        assert youtube_video_id(text) == vid, text
    assert parse_youtube_command("Play") is None
    assert parse_youtube_command("PlayYouTube:" + vid) == f"v={vid}"


def diagnostic_unique_ids() -> list[str]:
    return [f"{MAC}_power", f"{MAC}_cers_viewing", f"{MAC}_dial_running"]


async def test_diagnostic_sensors_do_not_exist_by_default(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    registry = er.async_get(hass)
    for unique_id in diagnostic_unique_ids():
        assert registry.async_get_entity_id("binary_sensor", DOMAIN, unique_id) is None
    assert registry.async_get_entity_id("binary_sensor", DOMAIN, f"{MAC}_power") is None
    # The useful entities are there.
    assert hass.states.get(entity_id(hass, "sensor", "state")) is not None


async def test_diagnostic_sensors_follow_the_option(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    registry = er.async_get(hass)

    set_options(hass, setup, {**setup.options, "show_diagnostic_sensors": True})
    await hass.async_block_till_done()
    for key in ("cers_viewing", "dial_running"):
        eid = entity_id(hass, "binary_sensor", key)
        assert registry.async_get(eid).disabled_by is None
        assert hass.states.get(eid) is not None

    set_options(hass, setup, {**setup.options, "show_diagnostic_sensors": False})
    await hass.async_block_till_done()
    for unique_id in diagnostic_unique_ids():
        assert registry.async_get_entity_id("binary_sensor", DOMAIN, unique_id) is None


async def test_existing_players_lose_the_diagnostic_sensors_until_the_option_is_on(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    base = make_entry()
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=base.title,
        unique_id=MAC,
        version=1,
        minor_version=1,
        data=dict(base.data),
        options={},
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    # One left on (how earlier versions created it), one switched off by an interim version.
    registry.async_get_or_create(
        "binary_sensor", DOMAIN, f"{MAC}_cers_viewing", config_entry=entry, suggested_object_id="cers"
    )
    off = registry.async_get_or_create(
        "binary_sensor",
        DOMAIN,
        f"{MAC}_dial_running",
        config_entry=entry,
        suggested_object_id="dial",
        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
    )
    assert off.disabled_by is er.RegistryEntryDisabler.INTEGRATION

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.minor_version == 2
    for unique_id in diagnostic_unique_ids():
        assert registry.async_get_entity_id("binary_sensor", DOMAIN, unique_id) is None

    # Turning the option on brings them back, enabled.
    set_options(hass, entry, {"show_diagnostic_sensors": True})
    await hass.async_block_till_done()
    for key in ("cers_viewing", "dial_running"):
        eid = entity_id(hass, "binary_sensor", key)
        assert registry.async_get(eid).disabled_by is None
    await hass.config_entries.async_unload(entry.entry_id)


async def test_eject_service_and_button(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    await hass.services.async_call(DOMAIN, "eject", {"entity_id": mp}, blocking=True)
    assert mock_player.ircc == [IRCC_CODES["Eject"]]

    mock_player.ircc.clear()
    button = entity_id(hass, "button", "eject")
    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    assert mock_player.ircc == [IRCC_CODES["Eject"]]


# ---------------------------------------------------------------- diagnostics


async def test_diagnostics_redacts_secrets(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    diag = await async_get_config_entry_diagnostics(hass, setup)
    text = str(diag)
    assert "1234" not in text and "test-client" not in text and "127.0.0.1" not in text
    assert diag["data"]["ready"] is True
    assert "Netflix" in diag["apps"]
    assert diag["limited_mode"] is False
    assert diag["data"]["app"] is None
    assert diag["player_commands"] == setup.runtime_data.player_commands != {}
    assert diag["added_commands"] == sorted(setup.runtime_data.extra_commands)


async def test_flow_pairing_busy_player_is_reported_as_busy(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    mock_player.register_busy = True
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AUTO_DISCOVERY: False}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "busy"

    # Busy again after the PIN is entered: stay on the form with a retry message.
    mock_player.register_busy = False
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AUTO_DISCOVERY: False}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1"}
    )
    assert result["step_id"] == "pair"
    mock_player.register_busy = True
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: "1234"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "busy"}


async def test_flow_unsupported_device_gets_its_own_error(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    mock_player.not_a_player = True
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AUTO_DISCOVERY: False}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unsupported_model"}
    assert "returned HTTP 404" in result["description_placeholders"]["reason"]


async def test_flow_refused_connection_gets_its_own_error(
    hass: HomeAssistant, socket_enabled, monkeypatch
) -> None:
    import socket

    from custom_components.sony_ubp import client as client_module

    with socket.socket() as sock:  # grab a free port, then close it so connections are refused
        sock.bind(("127.0.0.1", 0))
        closed_port = sock.getsockname()[1]
    monkeypatch.setattr(client_module, "PORT_CERS", closed_port)

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AUTO_DISCOVERY: False}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "device_unavailable"}


async def test_flow_retries_before_reporting_unreachable(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    from custom_components.sony_ubp.client import SonyBdpClient, SonyBdpConnectionError

    calls = 0
    real = SonyBdpClient.get_system_info

    async def flaky(self):
        nonlocal calls
        calls += 1
        if calls < 3:
            raise SonyBdpConnectionError("timeout")
        return await real(self)

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AUTO_DISCOVERY: False}
    )
    with patch.object(SonyBdpClient, "get_system_info", flaky):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "127.0.0.1"}
        )
    assert calls == 3
    assert result["step_id"] == "pair"


async def _fail_setup(hass: HomeAssistant, ports: dict[int, str]):
    from custom_components.sony_ubp.client import SonyBdpClient, SonyBdpConnectionError

    async def down(self):
        raise SonyBdpConnectionError("GET http://127.0.0.1:50002/x: timeout")

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AUTO_DISCOVERY: False}
    )
    with patch.object(SonyBdpClient, "get_system_info", down), patch.object(
        SonyBdpClient, "get_dial_info", down  # the app launcher is down too: not limited mode
    ), patch.object(SonyBdpClient, "probe_ports", AsyncMock(return_value=ports)):
        return await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "127.0.0.1"}
        )


async def test_flow_nothing_answers_says_check_the_ip(hass: HomeAssistant) -> None:
    result = await _fail_setup(hass, {50001: "timeout", 50002: "timeout"})
    assert result["errors"] == {"base": "cannot_connect"}


async def test_flow_names_the_refused_ports(hass: HomeAssistant) -> None:
    result = await _fail_setup(
        hass, {50001: "refused", 50002: "refused", 50201: "open", 50202: "timeout"}
    )
    assert result["errors"] == {"base": "device_unavailable"}
    assert (
        result["description_placeholders"]["diagnostic"]
        == "Port 50001 refused, Port 50002 refused, Port 50202 timeout"
    )


async def test_flow_unknown_failure_shows_the_error(hass: HomeAssistant) -> None:
    result = await _fail_setup(hass, {50001: "open", 50002: "open"})
    assert result["errors"] == {"base": "unknown_error"}
    detail = result["description_placeholders"]["reason"]
    assert "timeout" in detail and "127.0.0.1" not in detail


async def test_flow_some_ports_silent_lists_them(hass: HomeAssistant) -> None:
    result = await _fail_setup(hass, {50001: "open", 50002: "timeout"})
    assert result["errors"] == {"base": "device_unavailable"}
    assert result["description_placeholders"]["diagnostic"] == "Port 50002 timeout"


async def test_redundant_binary_sensors_are_removed_and_power_is_diagnostic(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    from homeassistant.const import EntityCategory

    entry = make_entry(options={CONF_SHOW_DIAGNOSTICS: True})
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for key in ("content_active", "disc_present"):
        registry.async_get_or_create(
            "binary_sensor", DOMAIN, f"{MAC}_{key}", config_entry=entry, suggested_object_id=key
        )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    for key in ("content_active", "disc_present"):
        assert registry.async_get_entity_id("binary_sensor", DOMAIN, f"{MAC}_{key}") is None
    power = registry.async_get(entity_id(hass, "binary_sensor", "power"))
    assert power.entity_category is EntityCategory.DIAGNOSTIC
    await hass.config_entries.async_unload(entry.entry_id)


async def test_existing_entry_gets_generation_and_device_version(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    from homeassistant.helpers import device_registry as dr

    entry = make_entry()  # like a player added before the generation was stored
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.data[CONF_GENERATION] == "2017"
    device = find_device(hass)
    assert device.hw_version == "2017"
    assert device.model == "UBP-X700"


async def _quick_start_setup(hass: HomeAssistant, enabled: bool):
    entry = make_entry(options={CONF_QUICK_START: enabled, CONF_SHOW_DIAGNOSTICS: True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _states_when_silent(hass, entry, err, dial):
    from custom_components.sony_ubp.client import SonyBdpClient

    mp = entity_id(hass, "media_player", "media_player")
    power = entity_id(hass, "binary_sensor", "power")
    with patch.object(SonyBdpClient, "get_status", AsyncMock(side_effect=err)), patch.object(
        SonyBdpClient, "dial_state", AsyncMock(return_value=dial)
    ):
        await refresh_until_off(hass, entry)
    return hass.states.get(mp).state, hass.states.get(power).state


async def test_quick_start_standby_refused_reads_off(hass: HomeAssistant, mock_player: MockPlayer) -> None:
    from custom_components.sony_ubp.client import SonyBdpRefusedError

    entry = await _quick_start_setup(hass, True)
    assert await _states_when_silent(hass, entry, SonyBdpRefusedError("refused"), None) == ("off", "off")


async def test_quick_start_standby_dial_answers_reads_off(hass: HomeAssistant, mock_player: MockPlayer) -> None:
    from custom_components.sony_ubp.client import SonyBdpConnectionError

    entry = await _quick_start_setup(hass, True)
    assert await _states_when_silent(
        hass, entry, SonyBdpConnectionError("timeout"), "stopped"
    ) == ("off", "off")


async def test_quick_start_nothing_answers_reads_unavailable(hass: HomeAssistant, mock_player: MockPlayer) -> None:
    from custom_components.sony_ubp.client import SonyBdpConnectionError

    entry = await _quick_start_setup(hass, True)
    assert await _states_when_silent(
        hass, entry, SonyBdpConnectionError("timeout"), None
    ) == ("unavailable", "unavailable")


async def test_without_quick_start_silence_still_reads_off(hass: HomeAssistant, mock_player: MockPlayer) -> None:
    from custom_components.sony_ubp.client import SonyBdpConnectionError

    entry = await _quick_start_setup(hass, False)
    assert await _states_when_silent(
        hass, entry, SonyBdpConnectionError("timeout"), None
    ) == ("off", "off")


async def test_quick_start_comes_back_when_player_answers(hass: HomeAssistant, mock_player: MockPlayer) -> None:
    from custom_components.sony_ubp.client import SonyBdpConnectionError

    entry = await _quick_start_setup(hass, True)
    mp = entity_id(hass, "media_player", "media_player")
    await _states_when_silent(hass, entry, SonyBdpConnectionError("timeout"), None)
    assert hass.states.get(mp).state == "unavailable"
    await refresh(hass, entry)
    assert hass.states.get(mp).state == "idle"


async def test_existing_player_is_asked_about_quick_start(
    hass: HomeAssistant, hass_client, mock_player: MockPlayer
) -> None:
    from homeassistant.helpers import issue_registry as ir
    from homeassistant.setup import async_setup_component

    # Go through Home Assistant's real Repairs API, as the UI does: it opens the flow by
    # passing the issue's data to the first step, which once crashed with a KeyError (HTTP 500).
    assert await async_setup_component(hass, "repairs", {})
    entry = make_entry()  # set up before the option existed: no quick_start key
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"quick_start_choice_{entry.entry_id}")
    assert issue is not None and issue.is_fixable

    client = await hass_client()
    resp = await client.post(
        "/api/repairs/issues/fix", json={"handler": DOMAIN, "issue_id": issue.issue_id}
    )
    assert resp.status == 200
    form = await resp.json()
    assert form["type"] == "form"
    assert form["step_id"] == "confirm"

    resp = await client.post(
        f"/api/repairs/issues/fix/{form['flow_id']}", json={CONF_QUICK_START: True}
    )
    assert resp.status == 200
    assert (await resp.json())["type"] == "create_entry"
    assert entry.options[CONF_QUICK_START] is True

    await hass.async_block_till_done()  # the options change reloads the entry, which clears the issue
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue.issue_id) is None


async def test_player_that_already_chose_is_not_asked(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    from homeassistant.helpers import issue_registry as ir

    entry = await _quick_start_setup(hass, False)
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"quick_start_choice_{entry.entry_id}") is None


# ------------------------------------------------- Wake-on-LAN address follows the player
OTHER_MAC = "11:22:33:44:55:66"


async def _setup_with_mac(hass: HomeAssistant, stored_mac: str, **kw):
    entry = make_entry(**kw)
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_MAC: stored_mac})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_wol_mac_follows_the_player_but_identity_stays(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    from homeassistant.helpers import device_registry as dr

    entry = await _setup_with_mac(hass, OTHER_MAC)
    assert entry.state.name == "LOADED"
    assert entry.data[CONF_MAC] == MAC  # the player says its address is MAC
    assert entry.runtime_data.mac == MAC
    assert entry.unique_id == MAC  # identity untouched
    device = find_device(hass)
    assert device is not None


async def test_wol_mac_matching_is_left_alone(hass: HomeAssistant, mock_player: MockPlayer) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    with patch.object(
        hass.config_entries, "async_update_entry", wraps=hass.config_entries.async_update_entry
    ) as upd:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    # generation is stored the first time, but the address is not touched
    assert entry.data[CONF_MAC] == MAC
    for call in upd.call_args_list:
        assert call.kwargs["data"][CONF_MAC] == MAC


async def test_wol_mac_not_touched_while_player_is_off(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    mock_player.on = False
    entry = await _setup_with_mac(hass, OTHER_MAC)
    assert entry.state.name == "LOADED"
    assert entry.data[CONF_MAC] == OTHER_MAC


async def test_wol_mac_not_touched_when_player_reports_none(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    from custom_components.sony_ubp.client import SonyBdpClient

    async def no_mac(self):
        return {"name": "BDPlayer", "generation": "2017", "mac": None}

    entry = make_entry()
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_MAC: OTHER_MAC})
    with patch.object(SonyBdpClient, "get_system_info", no_mac):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.data[CONF_MAC] == OTHER_MAC


async def test_wol_mac_never_taken_from_another_player(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    other = MockConfigEntry(
        domain=DOMAIN,
        title="Other player",
        unique_id=MAC,  # the address the mock player reports belongs to this entry
        data={CONF_HOST: "10.9.9.9", CONF_CLIENT_ID: "x", CONF_PIN: "1", CONF_MAC: MAC},
    )
    other.add_to_hass(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="This player",
        unique_id=OTHER_MAC,
        data={CONF_HOST: "127.0.0.1", CONF_CLIENT_ID: "y", CONF_PIN: "1234", CONF_MAC: OTHER_MAC},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.data[CONF_MAC] == OTHER_MAC


async def test_wol_mac_check_failure_never_blocks_setup(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    from custom_components.sony_ubp.client import SonyBdpClient, SonyBdpConnectionError

    entry = make_entry()
    entry.add_to_hass(hass)
    real = SonyBdpClient.get_system_info
    calls = 0

    async def flaky(self):
        nonlocal calls
        calls += 1
        if calls > 0:
            raise SonyBdpConnectionError("timeout")
        return await real(self)

    with patch.object(SonyBdpClient, "get_system_info", flaky):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state.name == "LOADED"
    assert entry.data[CONF_MAC] == MAC


async def test_diagnostics_show_the_last_connection_failure(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    from custom_components.sony_ubp.client import SonyBdpClient, SonyBdpRefusedError

    diag = await async_get_config_entry_diagnostics(hass, setup)
    assert diag["connection"]["last_success"] is not None
    assert diag["connection"]["last_failure"] is None

    with patch.object(
        SonyBdpClient, "get_status", AsyncMock(side_effect=SonyBdpRefusedError("GET http://127.0.0.1:50002/x refused"))
    ):
        await refresh(hass, setup)
    diag = await async_get_config_entry_diagnostics(hass, setup)
    failure = diag["connection"]["last_failure"]
    assert failure["kind"] == "refused"
    assert "SonyBdpRefusedError" in failure["error"]
    assert "127.0.0.1" not in failure["error"]
    assert diag["quick_start"] is False


# ------------------------------------------------------------ remote command discovery


def _unsupported_issues(hass: HomeAssistant):
    from homeassistant.helpers import issue_registry as ir

    return [
        i
        for i in ir.async_get(hass).issues.values()
        if i.domain == DOMAIN and i.translation_key == "unsupported_remote_commands"
    ]


async def _reload(hass: HomeAssistant, entry) -> None:
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_supported_remote_commands_raise_no_issue(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    assert _unsupported_issues(hass) == []


async def test_new_remote_commands_make_one_persistent_issue_with_a_prefilled_report(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    from urllib.parse import parse_qs, urlparse

    mock_player.remote_commands["Foo"] = "AAA="
    mock_player.remote_commands["Bar"] = "BBB="
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    [issue] = _unsupported_issues(hass)
    assert issue.is_persistent
    assert not issue.is_fixable
    assert "`Bar`" in issue.translation_placeholders["commands"]
    url = urlparse(issue.learn_more_url)
    assert url.path.endswith("/issues/new")
    query = parse_qs(url.query)
    assert query["template"] == ["new_commands.yml"]
    assert query["commands"] == ["Bar: BBB=\nFoo: AAA="]
    assert query["model"][0]

    # A restart scans again and keeps the same single item.
    await _reload(hass, entry)
    assert len(_unsupported_issues(hass)) == 1
    await hass.config_entries.async_unload(entry.entry_id)


async def test_ignoring_the_remote_command_issue_sticks(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    from homeassistant.helpers import issue_registry as ir

    mock_player.remote_commands["Foo"] = "AAA="
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    [issue] = _unsupported_issues(hass)
    ir.async_ignore_issue(hass, DOMAIN, issue.issue_id, True)
    await _reload(hass, entry)
    [issue] = _unsupported_issues(hass)
    assert issue.dismissed_version is not None
    await hass.config_entries.async_unload(entry.entry_id)


async def test_remote_command_issue_goes_when_the_integration_supports_it(
    hass: HomeAssistant, mock_player: MockPlayer, monkeypatch
) -> None:
    from custom_components.sony_ubp import IRCC_CODES

    mock_player.remote_commands["Foo"] = "AAA="
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert len(_unsupported_issues(hass)) == 1

    monkeypatch.setitem(IRCC_CODES, "Foo", "AAA=")  # a release that adds it
    await _reload(hass, entry)
    assert _unsupported_issues(hass) == []

    await hass.config_entries.async_unload(entry.entry_id)


async def test_a_new_command_after_ignoring_raises_a_fresh_item(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    from homeassistant.helpers import issue_registry as ir

    mock_player.remote_commands["Foo"] = "AAA="
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    [first] = _unsupported_issues(hass)
    ir.async_ignore_issue(hass, DOMAIN, first.issue_id, True)

    mock_player.remote_commands["Baz"] = "CCC="  # new firmware
    await _reload(hass, entry)
    [second] = _unsupported_issues(hass)
    assert second.issue_id != first.issue_id
    assert second.dismissed_version is None
    assert "`Baz`" in second.translation_placeholders["commands"]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_scan_option_rescans_and_is_not_stored(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    from homeassistant.helpers import issue_registry as ir

    mock_player.remote_commands["Foo"] = "AAA="
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    [issue] = _unsupported_issues(hass)
    ir.async_ignore_issue(hass, DOMAIN, issue.issue_id, True)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_SCAN_INTERVAL_ON: 20,
            CONF_SCAN_INTERVAL_OFF: 60,
            CONF_AUTO_DISCOVERY: True,
            CONF_QUICK_START: False,
            "advanced": {CONF_APP_SCAN_INTERVAL: 60, "scan_commands": True},
        },
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "scan_found"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert "scan_commands" not in entry.options
    [issue] = _unsupported_issues(hass)
    assert issue.dismissed_version is None  # an ignored notice comes back
    await hass.config_entries.async_unload(entry.entry_id)


async def test_scan_option_says_when_nothing_new_was_found(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    result = await hass.config_entries.options.async_init(setup.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_SCAN_INTERVAL_ON: 20,
            CONF_SCAN_INTERVAL_OFF: 60,
            CONF_AUTO_DISCOVERY: True,
            CONF_QUICK_START: False,
            "advanced": {CONF_APP_SCAN_INTERVAL: 60, "scan_commands": True},
        },
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "scan_none"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "scan_commands" not in result["data"]
    await hass.async_block_till_done()


async def test_scan_option_says_so_when_the_player_cannot_be_asked(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    with patch(
        "custom_components.sony_ubp.SonyBdpClient.get_remote_commands",
        side_effect=SonyBdpConnectionError("off"),
    ):
        result = await hass.config_entries.options.async_init(setup.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_SCAN_INTERVAL_ON: 20,
                CONF_SCAN_INTERVAL_OFF: 60,
                CONF_AUTO_DISCOVERY: True,
                CONF_QUICK_START: False,
                "advanced": {CONF_APP_SCAN_INTERVAL: 60, "scan_commands": True},
            },
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "scan_failed"}


async def test_failed_remote_command_scan_does_not_stop_setup(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    with patch(
        "custom_components.sony_ubp.SonyBdpClient.get_remote_commands",
        side_effect=SonyBdpConnectionError("boom"),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert _unsupported_issues(hass) == []

    await hass.config_entries.async_unload(entry.entry_id)


async def test_removing_the_player_clears_its_remote_command_issues(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    mock_player.remote_commands["Foo"] = "AAA="
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert len(_unsupported_issues(hass)) == 1

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert _unsupported_issues(hass) == []


def test_translations_have_the_same_keys() -> None:
    import json
    from pathlib import Path

    def keys(node, prefix=""):
        out = set()
        for key, value in node.items():
            path = f"{prefix}{key}."
            out |= keys(value, path) if isinstance(value, dict) else {path}
        return out

    folder = Path(__file__).parent.parent / "custom_components" / "sony_ubp" / "translations"
    reference = keys(json.loads((folder / "en.json").read_text(encoding="utf-8")))
    for file in folder.glob("*.json"):
        found = keys(json.loads(file.read_text(encoding="utf-8")))
        assert found == reference, f"{file.name} differs: {sorted(found ^ reference)}"


# ----------------------------------------------------------------- limited mode


async def _limited_entry(hass: HomeAssistant, mock_player: MockPlayer):
    mock_player.cers_down = True
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AUTO_DISCOVERY: False}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1"}
    )
    return result


async def test_flow_offers_limited_mode_when_only_the_app_launcher_answers(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    result = await _limited_entry(hass, mock_player)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "limited"
    assert result["description_placeholders"]["host"] == "127.0.0.1"

    # Not ticking the box does not continue.
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"understand": False})
    assert result["step_id"] == "limited" and result["errors"] == {"base": "limited_confirm"}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"understand": True})
    result = await answer_quick_start(hass, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_HOST: "127.0.0.1",
        CONF_MAC: MAC,  # taken from the player's own DIAL wolMac
        CONF_MODEL: "UBP-X700",
        CONF_LIMITED: True,
    }
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.unique_id == MAC
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(entry.entry_id)


async def test_limited_mode_entities_and_commands(hass: HomeAssistant, mock_player: MockPlayer) -> None:
    result = await _limited_entry(hass, mock_player)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"understand": True})
    await answer_quick_start(hass, result)
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.state is ConfigEntryState.LOADED
    registry = er.async_get(hass)
    platforms = {e.domain for e in er.async_entries_for_config_entry(registry, entry.entry_id)}
    assert platforms == {"media_player", "sensor"}  # no remote, buttons or binary sensors
    assert registry.async_get_entity_id("sensor", DOMAIN, f"{MAC}_disc_format") is None

    mp = entity_id(hass, "media_player", "media_player")
    state = hass.states.get(mp)
    assert state.state == "idle"
    assert state.attributes["limited_mode"] is True
    assert "Netflix" in state.attributes["source_list"]
    assert hass.states.get(entity_id(hass, "sensor", "state")).state == "home"

    # Apps and YouTube work through the app launcher.
    await hass.services.async_call(
        "media_player", "select_source", {"entity_id": mp, "source": "Netflix"}, blocking=True
    )
    await hass.services.async_call(
        "media_player",
        "play_media",
        {"entity_id": mp, "media_content_type": "youtube", "media_content_id": "jNQXAC9IVRw"},
        blocking=True,
    )
    assert mock_player.launched == ["com.sony.iptv.type.NRDP", "com.sony.iptv.type.ytleanback"]
    assert mock_player.ircc == []

    # Buttons and turning off are not available.
    coordinator = entry.runtime_data
    with pytest.raises(ServiceValidationError, match="limited mode"):
        await coordinator.async_send("Home")
    with pytest.raises(HomeAssistantError, match="limited mode"):
        await coordinator.async_power_off()

    # The built-in video player shows as playing; an unanswering player shows as off.
    mock_player.dial = "running"
    await coordinator.async_refresh()
    assert hass.states.get(mp).state == "playing"
    assert hass.states.get(entity_id(hass, "sensor", "state")).state == "content"
    mock_player.on = False
    await coordinator.async_refresh()
    assert hass.states.get(mp).state == "playing"  # one miss: not off yet
    await coordinator.async_refresh()
    assert hass.states.get(mp).state == "off"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_limited_mode_notices_when_full_control_answers(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    from homeassistant.helpers import issue_registry as ir

    result = await _limited_entry(hass, mock_player)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"understand": True})
    await answer_quick_start(hass, result)
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    issue_id = f"full_control_available_{entry.entry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None

    mock_player.cers_down = False  # the owner turned Home Network Access Control on
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None
    await hass.config_entries.async_unload(entry.entry_id)


async def test_normal_flow_is_unchanged_when_the_control_port_is_not_a_player(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    # A 404 on the control port is "unsupported model", never limited mode.
    mock_player.not_a_player = True
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AUTO_DISCOVERY: False}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1"}
    )
    assert result["errors"] == {"base": "unsupported_model"}


# ------------------------------------------------------------- skipping pairing


async def _pair_step(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AUTO_DISCOVERY: False}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1"}
    )
    assert result["step_id"] == "pair"
    return result


async def test_pairing_can_be_skipped_after_a_warning(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    result = await _pair_step(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PIN: "", "skip_pairing": True}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "skip_pairing"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"understand": False})
    assert result["errors"] == {"base": "limited_confirm"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"understand": True})
    result = await answer_quick_start(hass, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["limited"] is True and result["data"]["skipped_pairing"] is True
    assert CONF_PIN not in result["data"] or result["data"][CONF_PIN] is None
    await hass.async_block_till_done()

    # A chosen skip does not nag about full control being available.
    from homeassistant.helpers import issue_registry as ir

    assert not [i for i in ir.async_get(hass).issues.values() if i.translation_key == "full_control_available"]
    await unload_all(hass)


async def test_empty_pin_without_skip_asks_for_the_pin(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    result = await _pair_step(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PIN: "", "skip_pairing": False}
    )
    assert result["step_id"] == "pair" and result["errors"] == {"base": "pin_required"}
    result = await finish_pairing(hass, result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "limited" not in result["data"]
    await unload_all(hass)


async def test_skip_is_refused_when_the_app_launcher_is_down(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    result = await _pair_step(hass)
    with patch(
        "custom_components.sony_ubp.config_flow.SonyBdpClient.get_dial_info",
        side_effect=SonyBdpConnectionError("down"),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PIN: "", "skip_pairing": True}
        )
    assert result["step_id"] == "pair" and result["errors"] == {"base": "skip_unavailable"}


# ------------------------------------------------------ reconfigure: pair a limited player


async def _limited_entry_created(hass: HomeAssistant, mock_player: MockPlayer):
    result = await _limited_entry(hass, mock_player)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"understand": True})
    await answer_quick_start(hass, result)
    await hass.async_block_till_done()
    return hass.config_entries.async_entries(DOMAIN)[0]


async def test_reconfigure_can_pair_a_limited_player(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    from homeassistant.helpers import issue_registry as ir

    entry = await _limited_entry_created(hass, mock_player)
    mock_player.cers_down = False  # the owner fixed the network settings
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"full_control_available_{entry.entry_id}")

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["reconfigure_address", "reconfigure_pair"]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "reconfigure_pair"}
    )
    assert result["step_id"] == "reconfigure_pair"
    result = await finish_pairing(hass, result["flow_id"])
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "paired_full_control"
    await hass.async_block_till_done()

    assert CONF_LIMITED not in entry.data and "skipped_pairing" not in entry.data
    assert entry.data[CONF_PIN] == "1234" and entry.data[CONF_CLIENT_ID]
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"full_control_available_{entry.entry_id}") is None
    assert not entry.runtime_data.limited
    await unload_all(hass)


async def test_reconfigure_pairing_explains_when_the_control_ports_are_still_closed(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    entry = await _limited_entry_created(hass, mock_player)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "reconfigure_pair"}
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "pairing_unavailable"
    assert entry.data[CONF_LIMITED] is True
    await unload_all(hass)


async def _new_address_for_limited(hass: HomeAssistant, entry, host: str):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "reconfigure_address"}
    )
    assert result["step_id"] == "reconfigure_address"
    return await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: host})


async def _limited_entry_at_an_old_address(hass: HomeAssistant, mock_player: MockPlayer):
    """A limited player whose stored address is out of date (192.0.2.9)."""
    entry = await _limited_entry_created(hass, mock_player)
    await hass.config_entries.async_unload(entry.entry_id)
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_HOST: "192.0.2.9"})
    return entry


async def test_reconfigure_of_a_limited_player_accepts_the_same_player(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    entry = await _limited_entry_at_an_old_address(hass, mock_player)
    result = await _new_address_for_limited(hass, entry, "127.0.0.1")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == "127.0.0.1" and entry.data[CONF_LIMITED] is True
    await unload_all(hass)


async def test_reconfigure_of_a_limited_player_asks_about_a_new_address(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    entry = await _limited_entry_at_an_old_address(hass, mock_player)
    mock_player.mac = "11:22:33:44:55:66"  # a different Sony player answers at the new address
    result = await _new_address_for_limited(hass, entry, "127.0.0.1")
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "reconfigure_confirm_mac"
    assert result["description_placeholders"]["mac"] == "11:22:33:44:55:66"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"same_player": False})
    assert result["errors"] == {"base": "same_player_confirm"}
    assert entry.data[CONF_HOST] == "192.0.2.9" and entry.data[CONF_MAC] == MAC

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"same_player": True})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == "127.0.0.1" and entry.data[CONF_MAC] == "11:22:33:44:55:66"
    assert entry.unique_id == MAC
    await unload_all(hass)


async def test_reconfigure_of_a_normal_player_goes_straight_to_the_address(
    hass: HomeAssistant, mock_player: MockPlayer, setup, caplog: pytest.LogCaptureFixture
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": setup.entry_id}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "reconfigure_address"
    before = setup.runtime_data
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: "127.0.0.1"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    assert setup.runtime_data is not before
    if hasattr(config_entries, "OptionsFlowWithReload"):
        assert "update listener" not in caplog.text


async def test_limited_turn_on_sends_wake_on_lan_even_when_the_launcher_answers(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    result = await _limited_entry(hass, mock_player)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"understand": True})
    await answer_quick_start(hass, result)
    await hass.async_block_till_done()
    mp = entity_id(hass, "media_player", "media_player")
    assert hass.states.get(mp).state == "idle"  # the launcher answers, as in some standby modes
    with patch(
        "custom_components.sony_ubp.coordinator.async_send_magic_packet", new=AsyncMock()
    ) as wake:
        await hass.services.async_call("media_player", "turn_on", {"entity_id": mp}, blocking=True)
        wake.assert_awaited_once_with(MAC, "127.0.0.1")
    await unload_all(hass)


async def test_limited_players_get_a_wake_button_only_with_quick_start(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    from custom_components.sony_ubp.const import CONF_QUICK_START

    hass.config.language = "de"
    result = await _limited_entry(hass, mock_player)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"understand": True})
    await answer_quick_start(hass, result)
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    registry = er.async_get(hass)

    def buttons():
        return [e for e in er.async_entries_for_config_entry(registry, entry.entry_id) if e.domain == "button"]

    assert buttons() == []  # Quick Start is off

    set_options(hass, entry, {**entry.options, CONF_QUICK_START: True})
    await hass.async_block_till_done()
    [button] = buttons()  # only Wake, no Eject, Home or Top menu
    assert button.unique_id.endswith("_wake")
    assert hass.states.get(button.entity_id).attributes["friendly_name"].endswith(" Aufwecken")
    with patch(
        "custom_components.sony_ubp.coordinator.async_send_magic_packet", new=AsyncMock()
    ) as wake:
        await hass.services.async_call("button", "press", {"entity_id": button.entity_id}, blocking=True)
        wake.assert_awaited_once()

    set_options(hass, entry, {**entry.options, CONF_QUICK_START: False})
    await hass.async_block_till_done()
    assert buttons() == []
    await unload_all(hass)


async def test_commands_the_player_lists_are_added_automatically(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    mock_player.remote_commands["PartyOn"] = "AAAAAgAAAJcAAAAYAw=="
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    remote = entity_id(hass, "remote", "remote")

    await hass.services.async_call(
        "remote",
        "send_command",
        {"entity_id": remote, "command": ["partyon", "Down"], "delay_secs": 0},
        blocking=True,
    )
    assert mock_player.ircc == ["AAAAAgAAAJcAAAAYAw==", IRCC_CODES["Down"]]  # the player's own code, then ours

    # A name nobody lists is still rejected before anything is sent.
    mock_player.ircc.clear()
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "remote",
            "send_command",
            {"entity_id": remote, "command": ["Down", "PartyUp"]},
            blocking=True,
        )
    assert mock_player.ircc == []
    await hass.config_entries.async_unload(entry.entry_id)


async def test_command_list_is_learned_when_the_player_comes_on_later(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    mock_player.remote_commands["PartyOn"] = "AAAAAgAAAJcAAAAYAw=="
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    # As if the player had been off at start and was now seen on for the first time.
    coordinator.extra_commands = {}
    coordinator.commands_scanned = False
    coordinator._was_ready = False
    await coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.extra_commands == {"partyon": "AAAAAgAAAJcAAAAYAw=="}
    await hass.config_entries.async_unload(entry.entry_id)


async def test_options_can_list_the_commands_the_player_reports(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    mock_player.remote_commands["PartyOn"] = "AAAAAgAAAJcAAAAYAw=="
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_SCAN_INTERVAL_ON: 20,
            CONF_SCAN_INTERVAL_OFF: 60,
            CONF_AUTO_DISCOVERY: True,
            CONF_QUICK_START: False,
            "advanced": {CONF_APP_SCAN_INTERVAL: 60, "list_commands": True},
        },
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "list_commands"
    placeholders = result["description_placeholders"]
    assert "PartyOn" in placeholders["commands"] and "Play" in placeholders["commands"]
    assert placeholders["added"] == "PartyOn"
    assert int(placeholders["count"]) == len(entry.runtime_data.player_commands)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "list_commands" not in result["data"]
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(entry.entry_id)


async def test_known_player_only_commands_raise_no_notice_but_still_work(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    mock_player.remote_commands["PartyOn"] = "AAAAAgAAAJcAAAAYAw=="
    mock_player.remote_commands["ZoomIn"] = "AAAAAgAAAJcAAAAZAw=="
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _unsupported_issues(hass) == []  # both are known, so no notice
    assert set(entry.runtime_data.extra_commands) == {"partyon", "zoomin"}  # but they are accepted

    mock_player.remote_commands["Foo"] = "AAAAAgAAAJcAAAAaAw=="  # a name nobody has reported
    await _reload(hass, entry)
    [issue] = _unsupported_issues(hass)
    assert "`Foo`" in issue.translation_placeholders["commands"]
    assert "PartyOn" not in issue.translation_placeholders["commands"]
    await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    ("limited", "quick_start", "reachable"),
    [(False, False, True), (False, True, False), (True, False, True), (True, True, True)],
)
async def test_silent_player_is_not_queried_at_startup(
    hass: HomeAssistant, mock_player: MockPlayer, limited: bool, quick_start: bool, reachable: bool
) -> None:
    entry = make_entry(options={CONF_QUICK_START: quick_start})
    entry.add_to_hass(hass)
    if limited:
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_LIMITED: True})
    ping = AsyncMock(return_value=False)
    with patch("custom_components.sony_ubp.client.SonyBdpClient.ping", ping):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert mock_player.requests == []
        coordinator = entry.runtime_data
        assert coordinator.data.ready is False
        assert coordinator.data.reachable is reachable

        # Later polls do not ping: they ask the player, and find it once it is there.
        await refresh(hass, entry)
        assert ping.await_count == 1
        assert coordinator.data.ready is True
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_reloads_once_without_a_deprecated_listener(
    hass: HomeAssistant, mock_player: MockPlayer, setup, caplog: pytest.LogCaptureFixture
) -> None:
    newer = hasattr(config_entries, "OptionsFlowWithReload")
    assert bool(setup.update_listeners) is not newer
    before = setup.runtime_data
    result = await hass.config_entries.options.async_init(setup.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"scan_interval_on": 33, "advanced": {}})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["type"] == "create_entry"
    assert setup.runtime_data is not before
    assert setup.runtime_data.update_interval.total_seconds() == 33
    assert "update listener" not in caplog.text


NEW_MAC = "11:22:33:44:55:66"


def _reports(mac: str):
    from custom_components.sony_ubp.client import SonyBdpClient

    info = {"name": "BDPlayer", "generation": "2017", "mac": mac}
    return patch.object(SonyBdpClient, "get_system_info", AsyncMock(return_value=info))


async def _reconfigure(hass: HomeAssistant, entry, host: str = "127.0.0.1"):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    return await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: host})


async def test_a_player_that_changed_its_network_address_is_kept(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    before = {e.entity_id for e in er.async_entries_for_config_entry(er.async_get(hass), setup.entry_id)}
    with _reports(NEW_MAC):
        # Discovery offers it as a new player: it cannot know better.
        offered = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_SSDP}, data=ssdp_info()
        )
        assert offered["step_id"] == "confirm"
        result = await _reconfigure(hass, setup)
        assert result["step_id"] == "reconfigure_confirm_mac"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"same_player": True})
        await hass.async_block_till_done(wait_background_tasks=True)
        assert result["reason"] == "reconfigure_successful"
        assert setup.unique_id == MAC and setup.data[CONF_MAC] == NEW_MAC
        assert hass.config_entries.flow.async_progress_by_handler(DOMAIN) == []  # the card is gone

        # From now on the new address is recognised, by discovery and by hand.
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_SSDP}, data=ssdp_info()
        )
        assert result["reason"] == "already_configured"
        result = await _reconfigure(hass, setup)
        assert result["reason"] == "reconfigure_successful"
        await hass.async_block_till_done(wait_background_tasks=True)
    after = {e.entity_id for e in er.async_entries_for_config_entry(er.async_get(hass), setup.entry_id)}
    assert before == after


async def test_adding_a_known_player_by_its_new_address_does_not_duplicate_it(
    hass: HomeAssistant, mock_player: MockPlayer
) -> None:
    entry = make_entry(host="192.0.2.9")
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_MAC: NEW_MAC})
    with _reports(NEW_MAC):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_AUTO_DISCOVERY: False})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: "127.0.0.1"})
        await hass.async_block_till_done(wait_background_tasks=True)
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "127.0.0.1" and len(hass.config_entries.async_entries(DOMAIN)) == 1
    await unload_all(hass)


async def test_reconfigure_refuses_the_address_of_another_added_player(
    hass: HomeAssistant, mock_player: MockPlayer, setup
) -> None:
    other = MockConfigEntry(
        domain=DOMAIN, unique_id=NEW_MAC, data={CONF_HOST: "192.0.2.9", CONF_MAC: NEW_MAC}
    )
    other.add_to_hass(hass)
    with _reports(NEW_MAC):
        result = await _reconfigure(hass, setup)
    assert result["step_id"] == "reconfigure_address" and result["errors"] == {"base": "wrong_device"}
    assert setup.data[CONF_MAC] == MAC


@pytest.mark.parametrize("enabled", [True, False])
async def test_setup_asks_about_quick_start(
    hass: HomeAssistant, mock_player: MockPlayer, enabled: bool
) -> None:
    result = await _pair_step(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: "1234"})
    assert result["step_id"] == "quick_start"
    assert not hass.config_entries.async_entries(DOMAIN)  # nothing is added before it is answered
    result = await answer_quick_start(hass, result, enabled)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"][CONF_QUICK_START] is enabled
    assert result["data"][CONF_PIN] == "1234"
    await unload_all(hass)


@pytest.mark.parametrize(
    ("typed", "asks"), [("AABBCCDDEEFF", True), ("aa:bb:cc:dd:ee:ff", False), ("aa-bb-cc-dd-ee-ff", False)]
)
async def test_a_mac_typed_without_colons_is_confirmed(
    hass: HomeAssistant, mock_player: MockPlayer, typed: str, asks: bool
) -> None:
    from custom_components.sony_ubp.client import SonyBdpClient

    no_mac = {"name": "BDPlayer", "generation": "2017", "mac": None}
    with patch.object(SonyBdpClient, "get_system_info", AsyncMock(return_value=no_mac)):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_AUTO_DISCOVERY: False})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_MAC: typed}
        )
        if asks:
            assert result["step_id"] == "confirm_typed_mac"
            assert result["description_placeholders"]["mac"] == MAC
            result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        assert result["step_id"] == "pair"
        result = await finish_pairing(hass, result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["data"][CONF_MAC] == MAC
    await unload_all(hass)


async def test_eject_action_exists_without_a_loaded_player(hass: HomeAssistant) -> None:
    from homeassistant.helpers import service

    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    # Older versions can only register it once a player loads.
    assert hass.services.has_service(DOMAIN, "eject") is hasattr(service, "async_register_platform_entity_service")


# ---------------------------------------------------------------- following a limited player's address


@pytest.mark.parametrize(
    ("limited", "auto", "seen_mac", "follows"),
    [
        (True, True, MAC, True),
        (True, False, MAC, False),  # "auto discovery" off: the typed address is kept
        (False, True, MAC, False),  # full-control players are followed by SSDP
        (True, True, "00:11:22:33:44:55", False),
    ],
)
async def test_dhcp_follows_a_limited_players_address(
    hass: HomeAssistant, mock_player: MockPlayer, limited: bool, auto: bool, seen_mac: str, follows: bool
) -> None:
    entry = make_entry(options={CONF_AUTO_DISCOVERY: auto, CONF_QUICK_START: False})
    entry.add_to_hass(hass)
    if limited:
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_LIMITED: True})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_DHCP},
        data=DhcpServiceInfo(ip="127.0.0.2", hostname="player", macaddress=seen_mac.replace(":", "").lower()),
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["type"] is FlowResultType.ABORT
    assert entry.data[CONF_HOST] == ("127.0.0.2" if follows else "127.0.0.1")
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
