"""Async client for Sony's legacy BDP-CE control protocols (CERS, IRCC, DIAL).

Reverse-engineered notes: https://github.com/kevinclark/sony-bdp-ip (docs/PROTOCOL.md).
This module deliberately has no Home Assistant imports so it can be tested on its own.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import ipaddress
import logging
import re
import socket
from typing import Any
from urllib.parse import parse_qs, urlparse
from xml.etree import ElementTree as ET

import aiohttp

from .const import (
    IRCC_CODES,
    PORT_CERS,
    PORT_DIAL,
    PORT_DMR,
    PORT_IRCC,
    VIDEO_APP_ID,
)

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = 5.0
PROBE_TIMEOUT = 2.0
# Ports seen on Sony BDP-CE players (see docs/protocol.md), probed only for diagnostics.
DIAGNOSTIC_PORTS = (50001, 50002, 50004, 50201, 50202, 52323, 54400, 10000)
IRCC_SERVICE = "urn:schemas-sony-com:service:IRCC:1"
_IRCC_LOWER = {name.lower(): name for name in IRCC_CODES}


class SonyBdpError(Exception):
    """Base error."""


class SonyBdpConnectionError(SonyBdpError):
    """The player did not answer (powered off, booting, or network problem)."""


class SonyBdpRefusedError(SonyBdpConnectionError):
    """The host answered but refused the connection (nothing listens on that port)."""


class SonyBdpUnsupportedError(SonyBdpError):
    """The host answered but does not look like a supported Sony BDP-CE style player."""


class SonyBdpAuthError(SonyBdpError):
    """The player rejected our credentials (not paired / PIN no longer valid)."""


class SonyBdpCommandError(SonyBdpError):
    """The player answered but refused the command."""


class SonyBdpBusyError(SonyBdpCommandError):
    """The player answered HTTP 503: it is busy or still starting. Try again shortly."""


class UnknownCommandError(SonyBdpError):
    """Not a known remote button name or IRCC code."""


def normalize_mac(value: str | None) -> str | None:
    """Return a lowercase aa:bb:cc:dd:ee:ff MAC, or None if it is not one."""
    if not value:
        return None
    cleaned = value.strip().lower().replace("-", ":")
    parts = cleaned.split(":")
    if len(parts) != 6 or any(len(p) != 2 for p in parts):
        return None
    try:
        int("".join(parts), 16)
    except ValueError:
        return None
    return cleaned


class InvalidVideoError(SonyBdpError):
    """The text given to PlayYouTube is not a YouTube video id or link."""


_YOUTUBE_COMMAND = re.compile(r"^playyoutube(?:[:\s]\s*(.*))?$", re.IGNORECASE | re.DOTALL)
_YOUTUBE_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


def youtube_video_id(value: str) -> str:
    """The 11-character video id from a bare id or a YouTube link (watch, youtu.be, shorts, embed, live)."""
    text = value.strip()
    if _YOUTUBE_ID.match(text):
        return text
    url = urlparse(text if "//" in text else f"//{text}")
    host = (url.hostname or "").lower()
    for prefix in ("www.", "m.", "music."):
        host = host.removeprefix(prefix)
    candidate = ""
    if host == "youtu.be":
        candidate = url.path.strip("/").split("/")[0]
    elif host == "youtube.com":
        query = parse_qs(url.query)
        if query.get("v"):
            candidate = query["v"][0]
        else:
            parts = [p for p in url.path.split("/") if p]
            if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v"):
                candidate = parts[1]
    if _YOUTUBE_ID.match(candidate):
        return candidate
    raise InvalidVideoError(value)


_YOUTUBE_PLAYLIST = re.compile(r"^(?:PL|OL|UU|FL|LL)[A-Za-z0-9_-]{16,}$")
_YOUTUBE_TIME = re.compile(r"^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?$", re.IGNORECASE)


def _youtube_seconds(text: str) -> int | None:
    """A start time such as 90, 90s or 1m30s as seconds, None if it is not one."""
    match = _YOUTUBE_TIME.match(text.strip())
    if not text.strip() or match is None:
        return None
    hours, minutes, seconds = (int(g) if g else 0 for g in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def youtube_payload(value: str) -> str:
    """The DIAL launch payload for a video id, playlist id or YouTube link.

    Tested on a UBP-X700: ``v=<id>`` opens a video, ``t=<seconds>`` starts it partway in, ``list=<id>`` alone opens
    the playlist at ``index`` (or its first entry), and ``v`` plus ``list`` plays the video and then carries on
    through the playlist. ``t`` and ``index`` are ignored by the player in the other combinations, so they are
    only sent where they work. Auto-generated Mixes (list ids starting RD) are not built from an id, so they
    are dropped and the video plays alone.
    """
    text = value.strip()
    video = playlist = ""
    index = start = None
    if _YOUTUBE_ID.match(text):
        video = text
    elif _YOUTUBE_PLAYLIST.match(text):
        playlist = text
    else:
        url = urlparse(text if "//" in text else f"//{text}")
        host = (url.hostname or "").lower()
        for prefix in ("www.", "m.", "music."):
            host = host.removeprefix(prefix)
        if host not in ("youtu.be", "youtube.com"):
            raise InvalidVideoError(value)
        query = parse_qs(url.query)
        try:
            video = youtube_video_id(text)
        except InvalidVideoError:
            video = ""
        playlist = (query.get("list") or [""])[0]
        if not _YOUTUBE_PLAYLIST.match(playlist):  # also drops Mixes (RD...)
            playlist = ""
        raw_index = (query.get("index") or [""])[0]
        index = int(raw_index) if raw_index.isdigit() and int(raw_index) > 0 else None
        start = _youtube_seconds((query.get("t") or query.get("start") or [""])[0])
    if not video and not playlist:
        raise InvalidVideoError(value)
    parts = []
    if video:
        parts.append(f"v={video}")
    if playlist:
        parts.append(f"list={playlist}")
    if playlist and not video and index:
        parts.append(f"index={index}")
    if video and start:
        parts.append(f"t={start}")
    return "&".join(parts)


def parse_youtube_command(command: str) -> str | None:
    """The launch payload if the command is "PlayYouTube:<video, playlist or link>", None for any other command."""
    match = _YOUTUBE_COMMAND.match(command.strip())
    if match is None:
        return None
    return youtube_payload(match.group(1) or "")


def resolve_ircc(command: str) -> str:
    """Turn a button name (case-insensitive) or raw base64 IRCC code into a code."""
    key = command.strip()
    name = _IRCC_LOWER.get(key.lower())
    if name:
        return IRCC_CODES[name]
    if len(key) >= 12:
        try:
            base64.b64decode(key, validate=True)
        except (binascii.Error, ValueError):
            pass
        else:
            return key
    raise UnknownCommandError(command)


def format_disc(disc: dict[str, str] | None) -> str | None:
    """Human description of the disc, e.g. 'UHD BD-ROM' or 'DVD VIDEO'."""
    if not disc:
        return None
    media_type = disc.get("mediaType") or disc.get("type") or ""
    media_format = disc.get("mediaFormat") or ""
    if media_format.upper() == "UHD":
        text = f"UHD {media_type}"
    elif not media_format or media_format.upper() == media_type.upper():
        text = media_type
    else:
        text = f"{media_type} {media_format}"
    return text.strip() or "Disc"


def _parse_xml(body: bytes) -> ET.Element:
    try:
        return ET.fromstring(body)
    except ET.ParseError as err:
        raise SonyBdpConnectionError(f"Unparseable response: {err}") from err


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


class SonyBdpClient:
    """Talks to one player. All requests are serialised: the player's network stack is fragile."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        client_id: str,
        pin: str | None = None,
    ) -> None:
        self._session = session
        self.host = host
        self.client_id = client_id
        self.pin = pin
        self._lock = asyncio.Lock()

    async def _tcp_open(self, port: int, timeout: float = PROBE_TIMEOUT) -> bool:
        """Return whether a TCP port accepts a connection, without sending application data."""
        writer = None
        try:
            async with asyncio.timeout(timeout):
                _, writer = await asyncio.open_connection(self.host, port)
            return True
        except (OSError, TimeoutError):
            return False
        finally:
            if writer is not None:
                writer.close()
                try:
                    await writer.wait_closed()
                except OSError:
                    pass

    async def is_reachable(
        self, *, limited: bool = False, quick_start: bool = False
    ) -> bool:
        """Fast network check used before expensive HTTP polls after an offline result.

        Limited mode relies only on DIAL. Paired mode checks CERS; with Quick Start
        enabled either CERS or DIAL is enough because standby may leave DIAL available.
        """
        if limited:
            return await self._tcp_open(PORT_DIAL)
        if not quick_start:
            return await self._tcp_open(PORT_CERS)

        probes = {
            asyncio.create_task(self._tcp_open(PORT_CERS)),
            asyncio.create_task(self._tcp_open(PORT_DIAL)),
        }
        try:
            for probe in asyncio.as_completed(probes):
                if await probe:
                    return True
            return False
        finally:
            for probe in probes:
                if not probe.done():
                    probe.cancel()
            await asyncio.gather(*probes, return_exceptions=True)

    # ------------------------------------------------------------------ plumbing

    def _cers_headers(self) -> dict[str, str]:
        headers = {
            "X-CERS-DEVICE-ID": self.client_id,
            "X-CERS-DEVICE-INFO": self.client_id,
        }
        if self.pin:
            token = base64.b64encode(f":{self.pin}".encode()).decode()
            headers["Authorization"] = f"Basic {token}"
        return headers

    async def _request(
        self,
        method: str,
        port: int,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        data: bytes | None = None,
        params: dict[str, str] | None = None,
        timeout: float = REQUEST_TIMEOUT,
    ) -> tuple[int, bytes]:
        url = f"http://{self.host}:{port}{path}"
        merged = {"Connection": "close", **(headers or {})}
        try:
            async with self._lock, asyncio.timeout(timeout):
                async with self._session.request(
                    method, url, headers=merged, data=data, params=params
                ) as resp:
                    return resp.status, await resp.read()
        except aiohttp.ClientConnectorError as err:
            if isinstance(err.os_error, ConnectionRefusedError):
                raise SonyBdpRefusedError(f"{method} {url}: refused") from err
            raise SonyBdpConnectionError(f"{method} {url}: {err}") from err
        except (TimeoutError, aiohttp.ClientError, OSError) as err:
            raise SonyBdpConnectionError(f"{method} {url}: {err}") from err

    # ---------------------------------------------------------------- no-auth info

    async def get_system_info(self) -> dict[str, Any]:
        """getSystemInformation (no pairing needed). Also proves the host is a player."""
        status, body = await self._request("GET", PORT_CERS, "/getSystemInformation")
        if status != 200:
            raise SonyBdpUnsupportedError(f"getSystemInformation returned HTTP {status}")
        try:
            root = ET.fromstring(body)
        except ET.ParseError as err:
            raise SonyBdpUnsupportedError(f"Unparseable response: {err}") from err
        mac = None
        for func in root.iter("function"):
            if func.get("name") == "WOL":
                for item in func.iter("functionItem"):
                    if item.get("field") == "MAC":
                        mac = normalize_mac(item.get("value"))
        name = root.findtext("name")
        if name is None and mac is None:
            raise SonyBdpUnsupportedError("Not a Sony BDP-CE style player")
        return {"name": name, "generation": root.findtext("generation"), "mac": mac}

    async def get_descriptor(self) -> dict[str, str | None]:
        """Model name and the name the owner gave the player, from the DLNA descriptor (best effort)."""
        result: dict[str, str | None] = {"model": None, "name": None}
        try:
            status, body = await self._request("GET", PORT_DMR, "/dmr.xml")
        except SonyBdpConnectionError:
            return result
        if status != 200:
            return result
        try:
            root = ET.fromstring(body)
        except ET.ParseError:
            return result
        for el in root.iter():
            tag = _local(el.tag)
            if el.text and el.text.strip():
                if tag == "modelName" and result["model"] is None:
                    result["model"] = el.text.strip()
                elif tag == "friendlyName" and result["name"] is None:
                    result["name"] = el.text.strip()
        return result

    async def get_dial_info(self) -> dict[str, str | None]:
        """What the app launcher (DIAL) says about the player. Used when the control ports cannot be reached.

        Raises SonyBdpConnectionError if nothing answers and SonyBdpUnsupportedError if what answers is not
        a Sony BDP video player. The Wake-on-LAN address comes from the player's own ``wolMac`` option.
        """
        status, body = await self._request("GET", PORT_DIAL, f"/apps/{VIDEO_APP_ID}")
        if status != 200:
            raise SonyBdpUnsupportedError(f"DIAL returned HTTP {status}")
        try:
            root = ET.fromstring(body)
        except ET.ParseError as err:
            raise SonyBdpUnsupportedError(f"Unparseable DIAL response: {err}") from err
        if not any(_local(el.tag) == "name" and (el.text or "").strip() == VIDEO_APP_ID for el in root.iter()):
            raise SonyBdpUnsupportedError("Not a Sony BDP app launcher")
        mac = None
        for el in root.iter():
            if _local(el.tag) == "options" and el.get("wolMac"):
                mac = normalize_mac(el.get("wolMac"))
        return {"mac": mac}

    async def get_model(self) -> str | None:
        """Model name from the DLNA descriptor, e.g. 'UBP-X700' (best effort)."""
        return (await self.get_descriptor())["model"]

    async def probe_ports(self, timeout: float = 3.0) -> dict[int, str]:
        """Plain TCP connect to the ports a Sony player is known to use.

        Used only to build a diagnostic line for failed setups. Never raises.
        Result values: open, refused, timeout, error.
        """

        async def one(port: int) -> tuple[int, str]:
            writer = None
            try:
                async with asyncio.timeout(timeout):
                    _, writer = await asyncio.open_connection(self.host, port)
                return port, "open"
            except ConnectionRefusedError:
                return port, "refused"
            except TimeoutError:
                return port, "timeout"
            except Exception:  # noqa: BLE001 - diagnostics must never raise
                return port, "error"
            finally:
                if writer is not None:
                    writer.close()

        return dict(await asyncio.gather(*(one(p) for p in DIAGNOSTIC_PORTS)))

    # --------------------------------------------------------------------- pairing

    async def begin_pairing(self, name: str) -> bool:
        """Start registration. True = the player now shows a PIN; False = already authorised."""
        self.pin = None
        status, _ = await self._request(
            "GET", PORT_CERS, "/register", headers=self._cers_headers(),
            params=self._register_params(name),
        )
        if status == 401:
            return True
        if status == 200:
            return False
        if status == 503:
            raise SonyBdpBusyError("the player is busy or still starting")
        raise SonyBdpCommandError(f"register returned HTTP {status}")

    async def complete_pairing(self, pin: str, name: str) -> bool:
        """Finish registration with the on-screen PIN. True on success."""
        self.pin = pin
        status, _ = await self._request(
            "GET", PORT_CERS, "/register", headers=self._cers_headers(),
            params=self._register_params(name),
        )
        if status == 200:
            return True
        self.pin = None
        if status == 401:
            return False
        if status == 503:
            raise SonyBdpBusyError("the player is busy or still starting")
        raise SonyBdpCommandError(f"register returned HTTP {status}")

    def _register_params(self, name: str) -> dict[str, str]:
        return {
            "name": name,
            "registrationType": "initial",
            "deviceId": self.client_id,
            "wolSupport": "true",
        }

    # ---------------------------------------------------------------------- status

    async def get_status(self) -> dict[str, Any]:
        """CERS getStatus -> {'viewing': bool, 'viewing_source': str|None, 'disc': dict|None}."""
        status, body = await self._request(
            "GET", PORT_CERS, "/getStatus", headers=self._cers_headers()
        )
        if status == 401:
            raise SonyBdpAuthError("Player rejected our credentials")
        if status != 200:
            raise SonyBdpConnectionError(f"getStatus returned HTTP {status}")
        root = _parse_xml(body)
        result: dict[str, Any] = {"viewing": False, "viewing_source": None, "disc": None}
        for st in root.iter("status"):
            items = {i.get("field"): i.get("value") for i in st.iter("statusItem")}
            if st.get("name") == "viewing":
                result["viewing"] = True
                result["viewing_source"] = items.get("source")
            elif st.get("name") == "disc":
                result["disc"] = items
        return result

    async def dial_state(self, app_id: str = VIDEO_APP_ID) -> str | None:
        """DIAL state of an app ('running'/'stopped'), or None if unknown."""
        try:
            status, body = await self._request("GET", PORT_DIAL, f"/apps/{app_id}")
        except SonyBdpConnectionError:
            return None
        if status != 200:
            return None
        try:
            root = ET.fromstring(body)
        except ET.ParseError:
            return None
        for el in root.iter():
            if _local(el.tag) == "state" and el.text:
                return el.text.strip().lower()
        return None

    # ------------------------------------------------------------------------ apps

    async def list_apps(self) -> dict[str, str]:
        """DIAL app list as {display name: app id}."""
        status, body = await self._request("GET", PORT_DIAL, "/appslist")
        if status != 200:
            raise SonyBdpCommandError(f"appslist returned HTTP {status}")
        root = _parse_xml(body)
        found: list[tuple[str, str]] = []
        for app in root.iter():
            if _local(app.tag) != "app":
                continue
            app_id = name = None
            for child in app:
                if _local(child.tag) == "id":
                    app_id = (child.text or "").strip()
                elif _local(child.tag) == "name":
                    name = (child.text or "").strip()
            if app_id and name:
                found.append((name, app_id))
        # Apps can share a name (Sony's retiring placeholder services do). Add the short id to those
        # so none of them is lost from the {name: id} map.
        counts = {n: sum(1 for m, _ in found if m == n) for n, _ in found}
        return {
            (f"{n} ({i.rsplit('.', 1)[-1]})" if counts[n] > 1 else n): i for n, i in found
        }

    async def get_remote_commands(self) -> dict[str, str]:
        """Return the player's advertised IRCC commands as {name: base64 code}.

        The CERS endpoint requires the same pairing headers as getStatus.
        """
        status, body = await self._request(
            "GET", PORT_CERS, "/getRemoteCommandList", headers=self._cers_headers()
        )
        if status == 401:
            raise SonyBdpAuthError("Player rejected our credentials")
        if status != 200:
            raise SonyBdpCommandError(
                f"getRemoteCommandList returned HTTP {status}"
            )
        root = _parse_xml(body)
        commands: dict[str, str] = {}
        for element in root.iter():
            if _local(element.tag) != "command":
                continue
            name = (element.get("name") or "").strip()
            code = (element.get("value") or "").strip()
            if name and code:
                commands[name] = code
        return commands

    async def launch_app(self, app_id: str, payload: str = "") -> None:
        """DIAL launch. Note: restarts the app if it is already running.

        The payload goes in the POST body. YouTube opens a specific video for "v=<video id>".
        """
        status, _ = await self._request(
            "POST", PORT_DIAL, f"/apps/{app_id}", data=payload.encode(),
            headers={"Content-Type": "text/plain"},
        )
        if status not in (200, 201, 202):
            raise SonyBdpCommandError(f"launch {app_id} returned HTTP {status}")

    # ------------------------------------------------------------------------ IRCC

    async def send_ircc(self, command: str) -> None:
        """Press a remote button (name or raw IRCC code). Needs pairing."""
        code = resolve_ircc(command)
        envelope = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:X_SendIRCC xmlns:u="{IRCC_SERVICE}"><IRCCCode>{code}</IRCCCode>'
            "</u:X_SendIRCC></s:Body></s:Envelope>"
        )
        headers = {
            "Content-Type": 'text/xml; charset="utf-8"',
            "SOAPACTION": f'"{IRCC_SERVICE}#X_SendIRCC"',
            **self._cers_headers(),
        }
        status, _ = await self._request(
            "POST", PORT_IRCC, "/upnp/control/IRCC", headers=headers,
            data=envelope.encode(),
        )
        if status == 401:
            raise SonyBdpAuthError("Player rejected our credentials")
        if status != 200:
            raise SonyBdpCommandError(f"X_SendIRCC returned HTTP {status}")


async def async_send_magic_packet(mac: str, host: str | None = None) -> None:
    """Broadcast a Wake-on-LAN packet (limited broadcast plus the host's /24 broadcast)."""
    normalized = normalize_mac(mac)
    if normalized is None:
        raise ValueError(f"Invalid MAC address: {mac}")
    packet = b"\xff" * 6 + bytes.fromhex(normalized.replace(":", "")) * 16
    targets = [("255.255.255.255", 9), ("255.255.255.255", 7)]
    if host:
        try:
            net = ipaddress.ip_network(f"{host}/24", strict=False)
        except ValueError:
            pass
        else:
            targets.append((str(net.broadcast_address), 9))

    def _send() -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            for target in targets:
                try:
                    sock.sendto(packet, target)
                except OSError as err:
                    _LOGGER.debug("WOL to %s failed: %s", target, err)

    await asyncio.get_running_loop().run_in_executor(None, _send)
