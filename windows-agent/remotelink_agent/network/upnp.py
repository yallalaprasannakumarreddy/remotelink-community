"""Minimal UPnP-IGD client: asks the router (if it allows) to forward the public port to this PC and reports the
router's WAN address, which reveals carrier-grade NAT (where port forwarding can never work)."""
from __future__ import annotations

import asyncio
import logging
import re
import socket
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from . import netinfo

log = logging.getLogger(__name__)
ST = "urn:schemas-upnp-org:device:InternetGatewayDevice:1"
SERVICES = ("urn:schemas-upnp-org:service:WANIPConnection:2", "urn:schemas-upnp-org:service:WANIPConnection:1",
            "urn:schemas-upnp-org:service:WANPPPConnection:1")


def _ssdp(timeout: float = 3.0) -> str | None:
    msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\n"
           f"ST: {ST}\r\n\r\n").encode()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        s.sendto(msg, ("239.255.255.250", 1900))
        try:
            data, _ = s.recvfrom(4096)
        except socket.timeout:
            return None
    m = re.search(r"(?im)^location:\s*(\S+)", data.decode("utf-8", "replace"))
    return m.group(1) if m else None


def _find_service(location: str) -> tuple[str, str] | None:
    with urllib.request.urlopen(location, timeout=4) as r:
        root = ET.fromstring(r.read())
    ns = {"d": "urn:schemas-upnp-org:device-1-0"}
    for svc in root.iter("{urn:schemas-upnp-org:device-1-0}service"):
        stype = svc.findtext("d:serviceType", namespaces=ns) or ""
        if stype in SERVICES:
            ctrl = svc.findtext("d:controlURL", namespaces=ns) or ""
            return stype, urllib.parse.urljoin(location, ctrl)
    return None


def _soap(url: str, stype: str, action: str, args: dict) -> str:
    inner = "".join(f"<{k}>{v}</{k}>" for k, v in args.items())
    body = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:{action} xmlns:u="{stype}">{inner}</u:{action}></s:Body></s:Envelope>')
    req = urllib.request.Request(url, body.encode(), {"Content-Type": 'text/xml; charset="utf-8"',
                                                      "SOAPAction": f'"{stype}#{action}"'})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.read().decode("utf-8", "replace")


def map_port(port: int, lan_ip: str) -> dict:
    loc = _ssdp()
    if not loc:
        return {"state": "unavailable", "detail": "No UPnP router found (UPnP may be off). Forward the port manually."}
    svc = _find_service(loc)
    if not svc:
        return {"state": "unavailable", "detail": "Router has no usable UPnP WAN service"}
    stype, ctrl = svc
    ext = ""
    try:
        m = re.search(r"<NewExternalIPAddress>([^<]*)<", _soap(ctrl, stype, "GetExternalIPAddress", {}))
        ext = m.group(1) if m else ""
    except Exception as e:
        log.debug("GetExternalIPAddress failed: %s", e)
    args = {"NewRemoteHost": "", "NewExternalPort": port, "NewProtocol": "TCP", "NewInternalPort": port,
            "NewInternalClient": lan_ip, "NewEnabled": 1, "NewPortMappingDescription": "RemoteLink", "NewLeaseDuration": 0}
    try:
        try:
            _soap(ctrl, stype, "AddPortMapping", args)
        except urllib.error.HTTPError:  # some routers only accept timed leases
            _soap(ctrl, stype, "AddPortMapping", {**args, "NewLeaseDuration": 3600})
    except Exception as e:
        return {"state": "error", "detail": f"Router refused the port mapping: {e}", "external_ip": ext}
    kind = netinfo.classify_ip(ext) if ext else "unknown"
    detail = f"Port {port} forwarded to {lan_ip}"
    if kind in ("cgnat", "private"):
        detail += f" - but the router's WAN address {ext} is not public (carrier-grade NAT): use the tunnel fallback"
    return {"state": "mapped", "detail": detail, "external_ip": ext, "wan_kind": kind}


class UpnpMapper:
    def __init__(self, agent) -> None:
        self.a = agent
        self._wake = asyncio.Event()
        self.status = {"state": "disabled", "detail": "UPnP disabled", "external_ip": "", "wan_kind": ""}

    def trigger(self) -> None:
        self._wake.set()

    async def run(self) -> None:
        while True:
            cfg = self.a.cfg.get()
            if cfg.enable_upnp:
                lan = netinfo.primary_lan_ip()
                if lan:
                    try:
                        self.status = await asyncio.to_thread(map_port, cfg.port, lan)
                    except Exception as e:
                        self.status = {"state": "error", "detail": f"{type(e).__name__}: {e}", "external_ip": "", "wan_kind": ""}
                    log.info("UPnP: %s", self.status["detail"])
            else:
                self.status = {"state": "disabled", "detail": "UPnP disabled in settings", "external_ip": "", "wan_kind": ""}
            try:
                await asyncio.wait_for(self._wake.wait(), 1200)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()
