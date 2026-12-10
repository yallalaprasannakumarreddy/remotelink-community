"""System controls: volume, media keys, brightness, lock/sleep/hibernate/restart/shutdown/sign-out."""
from __future__ import annotations

import logging
import threading

from . import ActionError, win32
from .shell import powershell_json, run_hidden, run_powershell

log = logging.getLogger(__name__)
MEDIA_VK = {"play_pause": 0xB3, "next": 0xB0, "prev": 0xB1, "stop": 0xB2, "mute": 0xAD, "vol_down": 0xAE, "vol_up": 0xAF}


class SystemController:
    def __init__(self, input_ctl) -> None:
        self.input = input_ctl
        self._com_local = threading.local()

    # --- volume (Core Audio via pycaw; falls back to media keys) -----------------------------
    def _endpoint(self):
        try:
            if not getattr(self._com_local, "init", False):
                import comtypes
                comtypes.CoInitialize()
                self._com_local.init = True
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            speakers = AudioUtilities.GetSpeakers()
            if hasattr(speakers, "EndpointVolume"):
                return speakers.EndpointVolume
            iface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            return cast(iface, POINTER(IAudioEndpointVolume))
        except Exception as e:
            log.debug("pycaw unavailable: %s", e)
            return None

    def get_volume(self) -> dict | None:
        ep = self._endpoint()
        if ep is None:
            return None
        return {"level": int(round(ep.GetMasterVolumeLevelScalar() * 100)), "muted": bool(ep.GetMute())}

    def set_volume(self, level: int) -> None:
        level = max(0, min(100, int(level)))
        ep = self._endpoint()
        if ep is not None:
            ep.SetMasterVolumeLevelScalar(level / 100.0, None)
            return
        for _ in range(50):  # fallback: each key press = 2 %
            self.input.tap(MEDIA_VK["vol_down"])
        for _ in range(level // 2):
            self.input.tap(MEDIA_VK["vol_up"])

    def set_mute(self, muted: bool) -> None:
        ep = self._endpoint()
        if ep is None:
            raise ActionError("volume_api_unavailable", "Install pycaw to set mute explicitly")
        ep.SetMute(1 if muted else 0, None)

    def step_volume(self, delta: int) -> None:
        cur = self.get_volume()
        if cur is not None:
            self.set_volume(cur["level"] + delta)
        else:
            for _ in range(max(1, abs(delta) // 2)):
                self.input.tap(MEDIA_VK["vol_up" if delta > 0 else "vol_down"])

    def media(self, action: str) -> None:
        if action not in ("play_pause", "next", "prev", "stop"):
            raise ActionError("bad_action")
        self.input.tap(MEDIA_VK[action])

    # --- brightness (internal panels via WMI) ------------------------------------------------
    def get_brightness(self) -> int | None:
        try:
            v = powershell_json("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness"
                                " | Select-Object -First 1 -ExpandProperty CurrentBrightness | ConvertTo-Json)", 8)
            return int(v) if v is not None else None
        except Exception:
            return None

    def set_brightness(self, level: int) -> None:
        level = max(0, min(100, int(level)))
        run_powershell("Invoke-CimMethod -InputObject (Get-CimInstance -Namespace root/WMI -ClassName "
                       f"WmiMonitorBrightnessMethods | Select-Object -First 1) -MethodName WmiSetBrightness "
                       f"-Arguments @{{Timeout=1; Brightness={level}}} | Out-Null", 10)
        if self.get_brightness() is None:
            raise ActionError("brightness_unsupported", "This display does not expose brightness control (external monitor?)")

    # --- power ---------------------------------------------------------------------------------
    def lock(self) -> None:
        win32.lock_workstation()

    def sleep(self) -> None:
        win32.suspend(False)

    def hibernate(self) -> None:
        win32.suspend(True)

    def restart(self, delay: int = 10) -> None:
        run_hidden(["shutdown", "/r", "/t", str(delay), "/c", "RemoteLink: restart requested from phone"])

    def shutdown(self, delay: int = 10) -> None:
        run_hidden(["shutdown", "/s", "/t", str(delay), "/c", "RemoteLink: shutdown requested from phone"])

    def signout(self) -> None:
        run_hidden(["shutdown", "/l"])

    def cancel_power(self) -> None:
        run_hidden(["shutdown", "/a"])
