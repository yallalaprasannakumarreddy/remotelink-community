"""Applications and windows: list/focus/minimise/maximise/close windows, launch apps, run commands, end tasks."""
from __future__ import annotations

import logging
import os
import re
import shlex
import time

import psutil

from . import ActionError, win32
from .shell import powershell_json

log = logging.getLogger(__name__)
PROTECTED = {"system", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe",
             "svchost.exe", "dwm.exe", "fontdrvhost.exe", "registry", "memory compression"}


class AppController:
    def __init__(self) -> None:
        self._start_cache: tuple[float, list[dict]] = (0.0, [])

    def windows(self) -> list[dict]:
        items = win32.enum_windows()
        for w in items:
            try:
                w["exe"] = psutil.Process(w["pid"]).name()
            except Exception:
                w["exe"] = ""
        return items

    def start_apps(self, refresh: bool = False) -> list[dict]:
        ts, cached = self._start_cache
        if cached and not refresh and time.time() - ts < 600:
            return cached
        data = powershell_json("Get-StartApps | Sort-Object Name | Select-Object Name,AppID | ConvertTo-Json -Compress", 30)
        if isinstance(data, dict):
            data = [data]
        apps = [{"name": d["Name"], "id": d["AppID"]} for d in (data or []) if d.get("Name") and d.get("AppID")]
        self._start_cache = (time.time(), apps)
        return apps

    def launch(self, app_id: str) -> None:
        """app_id is an AppID from start_apps(), a file path, or a URL."""
        if not app_id or len(app_id) > 1000:
            raise ActionError("bad_target")
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", app_id) or os.path.exists(app_id):
            os.startfile(app_id)  # type: ignore[attr-defined]
            return
        if app_id not in {a["id"] for a in self.start_apps()}:
            raise ActionError("bad_target", "App is no longer available. Refresh the app list.")
        import subprocess
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"], creationflags=0x08000000)

    def run(self, command: str) -> None:
        """Like the Win+R dialog: program, document or URL, optionally with arguments."""
        command = (command or "").strip()
        if not command or len(command) > 2000:
            raise ActionError("bad_command")
        try:
            tokens = shlex.split(command, posix=False)
        except ValueError:
            tokens = command.split(" ", 1)
        target = tokens[0].strip('"')
        params = " ".join(tokens[1:])
        if not win32.shell_execute(target, params):
            raise ActionError("launch_failed", f"Windows could not open: {target}")

    def window(self, hwnd: int, action: str) -> None:
        if action not in ("focus", "minimize", "maximize", "restore", "close"):
            raise ActionError("bad_action")
        win32.window_action(int(hwnd), action)

    def kill(self, pid: int, force: bool = False) -> None:
        try:
            p = psutil.Process(int(pid))
            name = p.name().lower()
        except psutil.NoSuchProcess:
            raise ActionError("no_such_process")
        if name in PROTECTED or pid in (0, 4, os.getpid()):
            raise ActionError("protected_process", f"{name} cannot be ended remotely")
        try:
            p.kill() if force else p.terminate()
        except psutil.AccessDenied:
            raise ActionError("access_denied", "Windows denied access (run the agent as administrator for elevated apps)")
