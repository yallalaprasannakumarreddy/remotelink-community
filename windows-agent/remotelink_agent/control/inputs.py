"""Mouse + keyboard controller. Works against any backend with the Win32Backend interface (tests use a fake)."""
from __future__ import annotations

import logging
import threading
from typing import Callable

from . import ActionError

log = logging.getLogger(__name__)

VK = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "enter": 0x0D, "tab": 0x09}
BUTTONS = {"left", "right", "middle", "x1", "x2"}


class InputController:
    def __init__(self, backend, monitors: Callable[[], list[dict]]) -> None:
        self.b = backend
        self._monitors = monitors
        self.monitor_index = 1
        self._keys: set[int] = set()
        self._buttons: set[str] = set()
        self._lock = threading.Lock()

    # --- geometry ---------------------------------------------------------------------
    def set_monitor(self, index: int) -> None:
        self.monitor_index = index

    def _rect(self) -> tuple[int, int, int, int]:
        mons = self._monitors()
        for m in mons:
            if m["index"] == self.monitor_index:
                return m["left"], m["top"], m["width"], m["height"]
        if mons:
            m = mons[0]
            return m["left"], m["top"], m["width"], m["height"]
        return self.b.virtual_rect()

    # --- mouse --------------------------------------------------------------------------
    def move_rel(self, dx: float, dy: float) -> None:
        x, y = self.b.cursor_pos()
        vx, vy, vw, vh = self.b.virtual_rect()
        nx = min(max(x + int(round(dx)), vx), vx + vw - 1)
        ny = min(max(y + int(round(dy)), vy), vy + vh - 1)
        self.b.move_abs(nx, ny)

    def move_norm(self, nx: float, ny: float) -> None:
        left, top, w, h = self._rect()
        nx, ny = min(max(nx, 0.0), 1.0), min(max(ny, 0.0), 1.0)
        self.b.move_abs(left + int(round(nx * (w - 1))), top + int(round(ny * (h - 1))))

    def button(self, name: str, down: bool) -> None:
        if name not in BUTTONS:
            raise ActionError("bad_button")
        with self._lock:
            (self._buttons.add if down else self._buttons.discard)(name)
        self.b.button(name, down)

    def click(self, name: str = "left", count: int = 1) -> None:
        for _ in range(max(1, min(count, 3))):
            self.button(name, True)
            self.button(name, False)

    def wheel(self, dx: float, dy: float) -> None:
        """Notches; dy > 0 scrolls up, dx > 0 scrolls right (Windows convention)."""
        self.b.wheel(int(round(max(-50, min(50, dx)) * 120)), int(round(max(-50, min(50, dy)) * 120)))

    # --- keyboard -------------------------------------------------------------------------
    def key(self, vk: int, down: bool) -> None:
        if not 1 <= vk <= 254:
            raise ActionError("bad_key")
        with self._lock:
            (self._keys.add if down else self._keys.discard)(vk)
        self.b.key(vk, down)

    def tap(self, vk: int) -> None:
        self.key(vk, True)
        self.key(vk, False)

    def text(self, s: str) -> None:
        for ch in s[:2000]:
            if ch == "\n":
                self.tap(VK["enter"])
            elif ch == "\t":
                self.tap(VK["tab"])
            elif ch == "\r":
                continue
            else:
                data = ch.encode("utf-16-le")
                for i in range(0, len(data), 2):
                    unit = data[i] | (data[i + 1] << 8)
                    self.b.unicode(unit, True)
                    self.b.unicode(unit, False)

    def chord(self, mods: list[str], vk: int | None = None, ch: str | None = None) -> None:
        mod_vks = [VK[m] for m in mods if m in ("ctrl", "alt", "shift", "win")]
        key_vk, need_shift = vk, False
        if key_vk is None and ch:
            r = self.b.vk_for_char(ch[0])
            if r is None:
                raise ActionError("unmapped_char")
            key_vk, need_shift = r
        if key_vk is None:
            raise ActionError("bad_key")
        if need_shift and VK["shift"] not in mod_vks:
            mod_vks.append(VK["shift"])
        try:
            for m in mod_vks:
                self.key(m, True)
            self.tap(key_vk)
        finally:
            for m in reversed(mod_vks):
                self.key(m, False)

    def release_all(self) -> None:
        """Safety net: called when a session ends so nothing stays stuck down."""
        with self._lock:
            keys, buttons = list(self._keys), list(self._buttons)
            self._keys.clear()
            self._buttons.clear()
        for b in buttons:
            try:
                self.b.button(b, False)
            except Exception:
                log.exception("release button")
        for k in keys:
            try:
                self.b.key(k, False)
            except Exception:
                log.exception("release key")
