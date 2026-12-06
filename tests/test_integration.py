"""Integration tests: real client + real coordinator against the simulated player."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er

from custom_components.sony_ubp.const import (
    CONF_CLIENT_ID,
    CONF_MAC,
    CONF_MODEL,
    CONF_PIN,
    DOMAIN,
    IRCC_CODES,
)
from custom_components.sony_ubp.diagnostics import async_get_config_entry_diagnostics

from .mock_player import DVD, UHD, MockPlayer

MAC = "aa:bb:cc:dd:ee:ff"


def make_entry(pin: str = "1234") -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="UBP-X700",
        unique_id=MAC,
        data={
            CONF_HOST: "127.0.0.1",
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
    await hass.async_block_till_done()
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def entity_id(hass: HomeAssistant, platform: str, key: str) -> str:
    found = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{MAC}_{key}")
    assert found is not None, f"{platform} {key} missing"
    return found


async def refresh(hass: HomeAssistant, entry) -> None:
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


# ----------------------------------------------------------------- config flow


async def test_config_flow_pairs_with_pin(hass: HomeAssistant, mock_player: MockPlayer) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1"}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "pair"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: "0000"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: "1234"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "UBP-X700"
    data = result["data"]
    assert data[CONF_HOST] == "127.0.0.1"
    assert data[CONF_PIN] == "1234"
    assert data[CONF_MAC] == MAC
    assert data[CONF_MODEL] == "UBP-X700"
    assert data[CONF_CLIENT_ID].startswith("homeassistant-")

    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.unique_id == MAC
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_config_flow_player_off(hass: HomeAssistant, mock_player: MockPlayer) -> None:
    mock_player.on = False
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_config_flow_duplicate(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


# --------------------------------------------------------------------- state


async def test_state_follows_player(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    active = entity_id(hass, "binary_sensor", "content_active")
    power = entity_id(hass, "binary_sensor", "power")
    disc_fmt = entity_id(hass, "sensor", "disc_format")
    disc = entity_id(hass, "binary_sensor", "disc_present")

    # On, at the home screen, no disc.
    assert hass.states.get(mp).state == "idle"
    assert hass.states.get(power).state == "on"
    assert hass.states.get(active).state == "off"
    assert hass.states.get(disc_fmt).state == "No disc"
    assert hass.states.get(disc).state == "off"

    # Disc inserted, not yet entered.
    mock_player.disc = UHD
    await refresh(hass, setup)
    assert hass.states.get(mp).state == "idle"
    assert hass.states.get(disc).state == "on"
    assert hass.states.get(disc_fmt).state == "UHD BD-ROM"

    # Disc plays (viewing + DIAL both up).
    mock_player.viewing = True
    mock_player.dial = "running"
    await refresh(hass, setup)
    state = hass.states.get(mp)
    assert state.state == "playing"
    assert state.attributes["media_title"] == "UHD BD-ROM"
    assert state.attributes["source"] == "Video Player"
    assert "Netflix" in state.attributes["source_list"]
    assert hass.states.get(active).state == "on"

    # DIAL alone is enough (viewing went missing in some firmware/quick-start states).
    mock_player.viewing = False
    await refresh(hass, setup)
    assert hass.states.get(mp).state == "playing"

    # Back at home.
    mock_player.dial = "stopped"
    mock_player.disc = DVD
    await refresh(hass, setup)
    assert hass.states.get(mp).state == "idle"

    # Powered off: still available, reads off.
    mock_player.on = False
    await refresh(hass, setup)
    assert hass.states.get(mp).state == "off"
    assert hass.states.get(power).state == "off"
    assert hass.states.get(active).state == "off"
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


async def test_turn_off_sends_power_once(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    for _ in range(3):  # Power is a toggle: repeats must not send it again
        await hass.services.async_call(
            "media_player", "turn_off", {"entity_id": mp}, blocking=True
        )
    assert mock_player.ircc == [IRCC_CODES["Power"]]


async def test_turn_off_ignored_when_already_off(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    mock_player.on = False
    await refresh(hass, setup)
    await hass.services.async_call("media_player", "turn_off", {"entity_id": mp}, blocking=True)
    assert mock_player.ircc == []


async def test_turn_on_wakes_once(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    mp = entity_id(hass, "media_player", "media_player")
    mock_player.on = False
    await refresh(hass, setup)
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


async def test_commands_fail_cleanly_when_off(hass: HomeAssistant, mock_player: MockPlayer, setup) -> None:
    remote = entity_id(hass, "remote", "remote")
    mock_player.on = False
    await refresh(hass, setup)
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
