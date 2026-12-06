"""Shared fixtures."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from custom_components.sony_ubp import client as client_module
from tests.mock_player import MockPlayer

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Let Home Assistant load custom_components/ in tests."""
    return


@pytest.fixture(autouse=True)
def mock_ssdp_scanner():
    """The manifest depends on ssdp; keep its real network scanner out of tests."""
    with patch("homeassistant.components.ssdp.async_setup", new=AsyncMock(return_value=True)):
        yield


@pytest.fixture
async def mock_player(socket_enabled, aiohttp_server, monkeypatch) -> MockPlayer:
    """A simulated player; every protocol port is redirected to one local server."""
    player = MockPlayer()
    server = await aiohttp_server(player.app())
    for name in ("PORT_CERS", "PORT_DIAL", "PORT_DMR", "PORT_IRCC"):
        monkeypatch.setattr(client_module, name, server.port)
    return player
