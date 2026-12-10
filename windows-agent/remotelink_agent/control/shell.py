"""Helpers for running PowerShell without flashing a console window."""
from __future__ import annotations

import json
import subprocess
import sys

CREATE_NO_WINDOW = 0x08000000


def run_powershell(script: str, timeout: float = 20.0) -> str:
    if sys.platform != "win32":
        raise RuntimeError("PowerShell is only available on Windows")
    prefix = "[Console]::OutputEncoding=[Text.Encoding]::UTF8;$ProgressPreference='SilentlyContinue';"
    cp = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", prefix + script],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )
    return cp.stdout.strip()


def powershell_json(script: str, timeout: float = 20.0):
    out = run_powershell(script, timeout)
    if not out:
        return None
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return None


def run_hidden(args: list[str], timeout: float = 15.0) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                          creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0)
