"""One agent per user session: named mutex + a named event the second launch uses to ask the first to show its window."""
from __future__ import annotations

import ctypes
import sys
import threading
from typing import Callable

IS_WIN = sys.platform == "win32"
_NAME, _EVT = "Local\\RemoteLinkAgentMutex", "Local\\RemoteLinkAgentShow"


class SingleInstance:
    def __init__(self) -> None:
        self.first = True
        self._h = None
        if IS_WIN:
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.CreateMutexW.restype = ctypes.c_void_p
            k.CreateEventW.restype = ctypes.c_void_p
            k.OpenEventW.restype = ctypes.c_void_p
            self._k = k
            self._h = k.CreateMutexW(None, False, _NAME)
            self.first = ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS

    def signal_existing(self) -> None:
        if IS_WIN:
            h = self._k.OpenEventW(0x0002, False, _EVT)  # EVENT_MODIFY_STATE
            if h:
                self._k.SetEvent(ctypes.c_void_p(h))
                self._k.CloseHandle(ctypes.c_void_p(h))

    def listen(self, on_show: Callable[[], None]) -> None:
        if not IS_WIN:
            return
        evt = self._k.CreateEventW(None, False, False, _EVT)

        def loop() -> None:
            while True:
                if self._k.WaitForSingleObject(ctypes.c_void_p(evt), 0xFFFFFFFF) == 0:
                    on_show()

        threading.Thread(target=loop, name="show-listener", daemon=True).start()
