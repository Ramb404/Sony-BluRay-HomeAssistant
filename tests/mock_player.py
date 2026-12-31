"""A simulated Sony BDP-CE player, built from what we observed on a real UBP-X700."""

from __future__ import annotations

import base64

from aiohttp import web

from custom_components.sony_ubp.const import IRCC_CODES

SYSTEM_INFO = """<?xml version="1.0" encoding="UTF-8"?>
<systemInformation>
  <name>BDPlayer</name>
  <generation>2017</generation>
  <supportFunction>
    <function name="Notification"/>
    <function name="WOL"><functionItem field="MAC" value="aa-bb-cc-dd-ee-ff"/></function>
  </supportFunction>
</systemInformation>"""

DMR = """<?xml version="1.0"?>
<root xmlns="urn:schemas-upnp-org:device-1-0"><device>
<friendlyName>Family Room UHD Blu Ray</friendlyName>
<modelName>UBP-X700</modelName></device></root>"""

APPS = """<?xml version="1.0" encoding="UTF-8"?>
<service>
  <app><id>com.sony.videoplayer</id><name>Video Player</name></app>
  <app><id>com.sony.iptv.type.NRDP</id><name>Netflix</name></app>
  <app><id>com.sony.iptv.type.ytleanback</id><name>YouTube</name></app>
  <app><id>com.sony.iptv.2351</id><name>This Service will be terminated on 12/31/2026</name></app>
  <app><id>com.sony.iptv.5836</id><name>This Service will be terminated on 12/31/2026</name></app>
</service>"""

DIAL = """<?xml version="1.0" encoding="UTF-8"?>
<service xmlns="urn:dial-multiscreen-org:schemas:dial" dialVer="2.0">
  <name>com.sony.videoplayer</name>
  <options allowStop="true" wolMac="{mac}"/>
  <state>{state}</state>
</service>"""

DVD = {"type": "DVD", "mediaType": "DVD", "mediaFormat": "VIDEO"}
UHD = {"type": "BD", "mediaType": "BD-ROM", "mediaFormat": "UHD"}


class MockPlayer:
    """Control it from tests, then point the client at it."""

    def __init__(self, pin: str = "1234") -> None:
        self.pin = pin
        self.mac = "aa:bb:cc:dd:ee:ff"  # what DIAL reports as wolMac
        self.on = True
        self.viewing = False
        self.disc: dict[str, str] | None = None
        self.dial = "stopped"
        self.app_states: dict[str, str] = {}
        self.dial_requests: list[str] = []
        self.ircc: list[str] = []
        self.launched: list[str] = []
        self.launch_bodies: list[str] = []
        self.requests: list[tuple[str, str]] = []
        self.soap_actions: list[str] = []
        self.remote_commands = dict(IRCC_CODES)  # a real player lists every built-in button

    # ------------------------------------------------------------------ helpers

    def _authorised(self, request: web.Request) -> bool:
        expected = "Basic " + base64.b64encode(f":{self.pin}".encode()).decode()
        return (
            request.headers.get("Authorization") == expected
            and bool(request.headers.get("X-CERS-DEVICE-ID"))
        )

    @web.middleware
    async def _middleware(self, request: web.Request, handler):
        self.requests.append((request.method, request.path))
        if getattr(self, "cers_down", False) and request.path in (
            "/getSystemInformation", "/register", "/getStatus", "/upnp/control/IRCC"
        ):
            # A newer model whose control ports are closed: only the app launcher and DLNA answer.
            request.transport.close()
            return web.Response(status=503)
        if not self.on:
            # Powered off: the connection just dies, like the real thing.
            request.transport.close()
            return web.Response(status=503)
        return await handler(request)

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self._middleware])
        app.router.add_get("/getSystemInformation", self._system_info)
        app.router.add_get("/dmr.xml", self._dmr)
        app.router.add_get("/register", self._register)
        app.router.add_get("/getStatus", self._status)
        app.router.add_get("/getRemoteCommandList", self._remote_commands)
        app.router.add_get("/appslist", self._apps)
        app.router.add_get("/apps/{app_id}", self._dial)
        app.router.add_post("/apps/{app_id}", self._launch)
        app.router.add_post("/upnp/control/IRCC", self._ircc)
        return app

    # ----------------------------------------------------------------- handlers

    async def _system_info(self, request: web.Request) -> web.Response:
        if getattr(self, "not_a_player", False):
            return web.Response(status=404)  # something else answers on this port
        return web.Response(text=SYSTEM_INFO, content_type="text/xml")

    async def _dmr(self, request: web.Request) -> web.Response:
        return web.Response(text=DMR, content_type="text/xml")

    async def _register(self, request: web.Request) -> web.Response:
        if getattr(self, "register_busy", False):
            return web.Response(status=503)
        return web.Response(status=200 if self._authorised(request) else 401)

    async def _status(self, request: web.Request) -> web.Response:
        if not self._authorised(request):
            return web.Response(status=401)
        parts = []
        if self.viewing:
            parts.append(
                '<status name="viewing"><statusItem field="class" value="video"/>'
                '<statusItem field="source" value="DVD"/></status>'
            )
        if self.disc:
            items = "".join(
                f'<statusItem field="{k}" value="{v}"/>' for k, v in self.disc.items()
            )
            parts.append(f'<status name="disc">{items}</status>')
        body = '<?xml version="1.0" encoding="UTF-8"?><statusList>' + "".join(parts) + "</statusList>"
        return web.Response(text=body, content_type="text/xml")

    async def _remote_commands(self, request: web.Request) -> web.Response:
        if not self._authorised(request):
            return web.Response(status=401)
        commands = "".join(
            f'<command name="{name}" value="{code}"/>'
            for name, code in self.remote_commands.items()
        )
        return web.Response(
            text=f"<remoteCommandList>{commands}</remoteCommandList>",
            content_type="text/xml",
        )

    async def _apps(self, request: web.Request) -> web.Response:
        return web.Response(text=APPS, content_type="text/xml")

    async def _dial(self, request: web.Request) -> web.Response:
        app_id = request.match_info["app_id"]
        self.dial_requests.append(app_id)
        state = self.dial if app_id == "com.sony.videoplayer" else self.app_states.get(app_id, "stopped")
        return web.Response(text=DIAL.format(state=state, mac=self.mac), content_type="text/xml")

    async def _launch(self, request: web.Request) -> web.Response:
        self.launched.append(request.match_info["app_id"])
        self.launch_bodies.append(await request.text())
        if request.headers.get("Content-Length") is None:
            return web.Response(status=411)
        return web.Response(status=201)

    async def _ircc(self, request: web.Request) -> web.Response:
        if not self._authorised(request):
            return web.Response(status=401)
        self.soap_actions.append(request.headers.get("SOAPACTION", ""))
        body = await request.text()
        self.ircc.append(body.split("<IRCCCode>")[1].split("</IRCCCode>")[0])
        return web.Response(text="<ok/>", content_type="text/xml")
