"""Host telemetry snapshot sent to the phone."""
from __future__ import annotations

import socket
import time

import psutil

from . import win32


def snapshot() -> dict:
    batt = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    vm = psutil.virtual_memory()
    return {
        "cpu": round(psutil.cpu_percent(interval=None), 1),
        "mem": round(vm.percent, 1),
        "battery": None if batt is None else {"percent": int(batt.percent), "plugged": bool(batt.power_plugged)},
        "uptime": int(time.time() - psutil.boot_time()),
        "window": win32.foreground_title()[:120],
    }


def static_info(host_name: str) -> dict:
    import platform
    return {"name": host_name or socket.gethostname(), "os": f"{platform.system()} {platform.release()}",
            "user": _user(), "cores": psutil.cpu_count(logical=True)}


def _user() -> str:
    try:
        import getpass
        return getpass.getuser()
    except Exception:
        return ""
