"""Local/public address helpers and CGNAT classification."""
from __future__ import annotations

import ipaddress
import logging
import socket

import aiohttp
import psutil

log = logging.getLogger(__name__)
_CGNAT = ipaddress.ip_network("100.64.0.0/10")


def classify_ip(ip: str) -> str:
    """loopback | linklocal | cgnat | private | public | invalid"""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return "invalid"
    if a.is_loopback:
        return "loopback"
    if a.is_link_local:
        return "linklocal"
    if a.version == 4 and a in _CGNAT:
        return "cgnat"
    if a.is_private:
        return "private"
    return "public"


def primary_lan_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("203.0.113.1", 9))  # TEST-NET address: nothing is sent, the OS just picks the route
            return s.getsockname()[0]
    except OSError:
        return None


def lan_addresses() -> list[dict]:
    """IPv4 addresses of up interfaces with MAC + subnet broadcast (the phone uses these for LAN connect and WoL)."""
    out, stats = [], psutil.net_if_stats()
    primary = primary_lan_ip()
    for name, addrs in psutil.net_if_addrs().items():
        if name not in stats or not stats[name].isup:
            continue
        mac = next((a.address.replace("-", ":").upper() for a in addrs if a.family == psutil.AF_LINK), "")
        for a in addrs:
            if a.family != socket.AF_INET or not a.netmask:
                continue
            if classify_ip(a.address) in ("loopback", "linklocal"):
                continue
            try:
                bc = str(ipaddress.IPv4Network(f"{a.address}/{a.netmask}", strict=False).broadcast_address)
            except ValueError:
                bc = "255.255.255.255"
            out.append({"ip": a.address, "broadcast": bc, "mac": mac, "iface": name, "primary": a.address == primary})
    out.sort(key=lambda d: not d["primary"])
    return out


async def public_ip(v6: bool = False) -> str | None:
    url = "https://api6.ipify.org" if v6 else "https://api.ipify.org"
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=6)) as http, http.get(url) as r:
            text = (await r.text()).strip()
            return text if classify_ip(text) != "invalid" else None
    except Exception:
        return None
