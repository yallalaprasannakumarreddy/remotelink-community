"""Wake-on-LAN readiness: what this laptop's hardware/OS can realistically do. Never claims more than it can verify."""
from __future__ import annotations

import logging
import re

import psutil

from . import ActionError
from .shell import powershell_json, run_hidden, run_powershell

log = logging.getLogger(__name__)


def adapters() -> list[dict]:
    """Physical network adapters with MAC, link state and WoL settings."""
    data = powershell_json(
        "$a=Get-NetAdapter -Physical | Select-Object Name,InterfaceDescription,MacAddress,Status,PhysicalMediaType;"
        "$p=@{};Get-NetAdapterPowerManagement -ErrorAction SilentlyContinue | ForEach-Object{$p[$_.Name]=$_};"
        "$a | ForEach-Object{[pscustomobject]@{name=$_.Name;desc=$_.InterfaceDescription;mac=$_.MacAddress;"
        "status=$_.Status;media=$_.PhysicalMediaType;magic=[string]$p[$_.Name].WakeOnMagicPacket;"
        "pattern=[string]$p[$_.Name].WakeOnPattern}} | ConvertTo-Json -Compress", 25)
    if isinstance(data, dict):
        data = [data]
    return data or []


def sleep_states() -> dict:
    """Parse `powercfg /a` (English Windows output assumed)."""
    out = run_hidden(["powercfg", "/a"]).stdout or ""
    avail = out.split("are not available")[0]
    return {"s3": "Standby (S3)" in avail, "modern_standby": "Standby (S0 Low Power Idle)" in avail,
            "hibernate": "Hibernate" in avail}


def fast_startup_enabled() -> bool | None:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Power") as k:
            return bool(winreg.QueryValueEx(k, "HiberbootEnabled")[0])
    except Exception:
        return None


def diagnose() -> dict:
    ads, states, fast = adapters(), sleep_states(), fast_startup_enabled()
    notes: list[str] = []
    wired = [a for a in ads if "802.3" in str(a.get("media", "")) and a.get("status") == "Up"]
    wifi = [a for a in ads if "802.11" in str(a.get("media", "")) or "Native" in str(a.get("media", ""))]
    if not wired:
        notes.append("No active Ethernet link. Wake-on-LAN over Wi-Fi works only on some adapters/BIOS and often not at all "
                     "from Modern Standby; Ethernet is by far the most reliable path.")
    if states.get("modern_standby") and not states.get("s3"):
        notes.append("This PC uses Modern Standby (S0). Magic-packet wake from this state is usually unsupported; "
                     "if the phone cannot wake it, try Hibernate or shut-down wake (needs BIOS support).")
    if fast:
        notes.append("Fast Startup is on: wake from 'Shut down' (S5) usually fails. Disable Fast Startup in Power Options.")
    for a in ads:
        if a.get("magic") not in ("Enabled", "") and a in wired:
            notes.append(f"'{a.get('name')}': 'Wake on Magic Packet' is {a.get('magic') or 'off'}. Use 'Prepare for wake' (admin).")
    notes.append("BIOS/UEFI must have 'Wake on LAN' / 'Power on by PCI-E' enabled; the router must forward the packet "
                 "(LAN broadcast works at home; from the internet you need a router WoL feature or a UDP forward).")
    return {"adapters": ads, "sleep": states, "fast_startup": fast, "wired_up": bool(wired), "wifi_present": bool(wifi),
            "macs": [a["mac"].replace("-", ":") for a in ads if a.get("mac")], "notes": notes}


def prepare() -> list[str]:
    """Best-effort: enable magic-packet wake on physical adapters (needs administrator rights)."""
    from . import win32
    if not win32.is_admin():
        raise ActionError("needs_admin", "Run the agent as administrator to change adapter power settings")
    done = []
    for a in adapters():
        name = a.get("name")
        if not name:
            continue
        run_powershell(f"Set-NetAdapterPowerManagement -Name '{name}' -WakeOnMagicPacket Enabled -ErrorAction SilentlyContinue", 15)
        run_hidden(["powercfg", "/deviceenablewake", a.get("desc") or name])
        done.append(name)
    return done


def local_macs() -> list[str]:
    """Cross-platform fallback: MAC addresses of up, non-loopback interfaces."""
    macs: list[str] = []
    stats = psutil.net_if_stats()
    for name, addrs in psutil.net_if_addrs().items():
        if name in stats and stats[name].isup:
            for a in addrs:
                if a.family == psutil.AF_LINK and re.match(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$", a.address or "") \
                        and a.address.lower() not in ("00:00:00:00:00:00",):
                    macs.append(a.address.replace("-", ":").upper())
    return sorted(set(macs))
