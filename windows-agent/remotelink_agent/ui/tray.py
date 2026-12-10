"""System-tray icon (pystray). Menu actions are posted to the Tk thread via window.post()."""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)


class Tray:
    def __init__(self, rt, window) -> None:
        self.rt, self.window, self.icon, self._state = rt, window, None, ""

    @staticmethod
    def _image(state: str):
        from PIL import Image, ImageDraw

        colors = {"connected": (63, 224, 255), "idle": (63, 140, 200), "paused": (150, 150, 150), "error": (255, 179, 71)}
        c = colors.get(state, colors["idle"])
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((6, 6, 58, 58), outline=c, width=6)
        d.ellipse((24, 24, 40, 40), fill=c)
        return img

    def start(self) -> bool:
        try:
            import pystray
        except Exception as e:
            log.warning("tray unavailable (%s); window stays available via second launch", e)
            return False
        post = self.window.post
        menu = pystray.Menu(
            pystray.MenuItem("Open RemoteLink", lambda i, t: post(self.window.show), default=True),
            pystray.MenuItem("Control phone (browser)", lambda i, t: post(self.rt.open_viewer)),
            pystray.MenuItem("Pair new phone (10 min)", lambda i, t: post(self.window.pair)),
            pystray.MenuItem("Pause remote control", lambda i, t: post(self.window.toggle_pause),
                             checked=lambda item: bool(self.rt.status().get("paused"))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit RemoteLink", lambda i, t: post(self.window.quit)),
        )
        self.icon = pystray.Icon("RemoteLink", self._image("idle"), "RemoteLink", menu)
        self.icon.run_detached()
        return True

    def update(self, st: dict) -> None:
        if self.icon is None:
            return
        state = "error" if (st.get("errors") or st.get("error")) else "paused" if st.get("paused") else \
            "connected" if st.get("phone") else "idle"
        if state != self._state:
            self._state = state
            self.icon.icon = self._image(state)
            self.icon.title = {"connected": "RemoteLink - phone connected", "paused": "RemoteLink - paused",
                               "error": "RemoteLink - needs attention", "idle": "RemoteLink - waiting for phone"}[state]

    def stop(self) -> None:
        if self.icon:
            try:
                self.icon.stop()
            except Exception:
                pass
