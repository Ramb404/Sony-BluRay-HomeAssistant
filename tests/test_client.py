"""Protocol client tests against the simulated player."""

from __future__ import annotations

import aiohttp
import pytest

from custom_components.sony_ubp.client import (
    SonyBdpAuthError,
    SonyBdpClient,
    SonyBdpConnectionError,
    UnknownCommandError,
    format_disc,
    normalize_mac,
    resolve_ircc,
)
from custom_components.sony_ubp.const import IRCC_CODES

from .mock_player import DVD, UHD, MockPlayer


@pytest.fixture
async def session():
    async with aiohttp.ClientSession() as sess:
        yield sess


def make(session, pin: str | None = "1234") -> SonyBdpClient:
    return SonyBdpClient(session, "127.0.0.1", "test-client", pin)


def test_helpers() -> None:
    assert normalize_mac("AA-BB-CC-DD-EE-FF") == "aa:bb:cc:dd:ee:ff"
    assert normalize_mac("nonsense") is None
    assert normalize_mac(None) is None
    assert resolve_ircc("play") == IRCC_CODES["Play"]
    assert resolve_ircc("TopMenu") == IRCC_CODES["TopMenu"]
    assert resolve_ircc("AAAAAwAAHFoAAAAaAw==") == "AAAAAwAAHFoAAAAaAw=="
    with pytest.raises(UnknownCommandError):
        resolve_ircc("Bogus")
    assert format_disc(UHD) == "UHD BD-ROM"
    assert format_disc(DVD) == "DVD VIDEO"
    assert format_disc(None) is None


async def test_system_info_and_model(session, mock_player: MockPlayer) -> None:
    client = make(session, None)
    info = await client.get_system_info()
    assert info["mac"] == "aa:bb:cc:dd:ee:ff"
    assert info["name"] == "BDPlayer"
    assert await client.get_model() == "UBP-X700"
    assert (await client.get_descriptor())["name"] == "Family Room UHD Blu Ray"


async def test_pairing(session, mock_player: MockPlayer) -> None:
    client = make(session, None)
    assert await client.begin_pairing("HA") is True  # 401 -> PIN on screen
    assert await client.complete_pairing("0000", "HA") is False
    assert client.pin is None
    assert await client.begin_pairing("HA") is True
    assert await client.complete_pairing("1234", "HA") is True
    assert client.pin == "1234"
    assert (await client.get_status())["disc"] is None


async def test_status_parsing(session, mock_player: MockPlayer) -> None:
    client = make(session)
    mock_player.disc = UHD
    mock_player.viewing = True
    status = await client.get_status()
    assert status == {"viewing": True, "viewing_source": "DVD", "disc": UHD}
    mock_player.viewing = False
    mock_player.disc = None
    assert await client.get_status() == {
        "viewing": False,
        "viewing_source": None,
        "disc": None,
    }


async def test_auth_error(session, mock_player: MockPlayer) -> None:
    with pytest.raises(SonyBdpAuthError):
        await make(session, "9999").get_status()
    with pytest.raises(SonyBdpAuthError):
        await make(session, "9999").send_ircc("Play")


async def test_powered_off_is_a_connection_error(session, mock_player: MockPlayer) -> None:
    mock_player.on = False
    with pytest.raises(SonyBdpConnectionError):
        await make(session).get_status()
    assert await make(session).dial_state() is None


async def test_dial_apps_and_launch(session, mock_player: MockPlayer) -> None:
    client = make(session)
    assert await client.dial_state() == "stopped"
    mock_player.dial = "running"
    assert await client.dial_state() == "running"
    apps = await client.list_apps()
    assert apps["Netflix"] == "com.sony.iptv.type.NRDP"
    assert len(apps) == 5  # three real apps and two same-named placeholders, kept apart
    await client.launch_app(apps["YouTube"])  # empty POST must carry Content-Length: 0
    assert mock_player.launched == ["com.sony.iptv.type.ytleanback"]


async def test_remote_command_list(session, mock_player: MockPlayer) -> None:
    client = make(session)
    mock_player.remote_commands["ExtraButton"] = "AAAAAwAAHFoAAABpAw=="
    assert await client.get_remote_commands() == mock_player.remote_commands

    with pytest.raises(SonyBdpAuthError):
        await make(session, "9999").get_remote_commands()


async def test_send_ircc(session, mock_player: MockPlayer) -> None:
    client = make(session)
    await client.send_ircc("eject")
    await client.send_ircc("AAAAAwAAHFoAAAAaAw==")
    assert mock_player.ircc == [IRCC_CODES["Eject"], "AAAAAwAAHFoAAAAaAw=="]
    assert mock_player.soap_actions[0] == '"urn:schemas-sony-com:service:IRCC:1#X_SendIRCC"'
    with pytest.raises(UnknownCommandError):
        await client.send_ircc("nope")
    assert len(mock_player.ircc) == 2
