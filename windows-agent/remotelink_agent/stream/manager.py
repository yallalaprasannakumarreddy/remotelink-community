"""Per-session screen streaming manager: picks WebRTC or WSS, adapts quality, publishes cursor + stats,
and falls back to WSS automatically when WebRTC cannot connect."""
from __future__ import annotations

import asyncio
import logging
import time

from ..control import ActionError
from . import capture
from .adaptive import AdaptiveController, NetSample
from .rtc import HAVE_RTC, RtcVideoStream, StreamParams
from .wsvideo import WsVideoStream

log = logging.getLogger(__name__)
RTC_CONNECT_TIMEOUT = 12.0


class ScreenManager:
    def __init__(self, session, agent) -> None:
        self.s, self.a = session, agent
        self.active = False
        self.mode = "auto"
        self.transport = ""
        self.params = StreamParams()
        self.ctl = AdaptiveController()
        self.rtc: RtcVideoStream | None = None
        self.ws: WsVideoStream | None = None
        self._tasks: list[asyncio.Task] = []
        self._rtc_ok = asyncio.Event()
        self._lock = asyncio.Lock()

    # --- lifecycle ---------------------------------------------------------------------------
    async def start(self, msg: dict) -> dict:
        async with self._lock:
            await self._stop_locked()
            cfg = self.a.cfg.get()
            mons = self.a.monitors()
            idx = int(msg.get("monitor", 1))
            if mons and idx not in [m["index"] for m in mons]:
                idx = mons[0]["index"]
            self.params = StreamParams(idx, capture.parse_viewport(msg.get("viewport")))
            max_fps = max(5, min(int(msg.get("max_fps") or cfg.stream_max_fps), cfg.stream_max_fps))
            max_w = max(480, min(int(msg.get("max_width") or cfg.stream_max_width), cfg.stream_max_width))
            self.ctl = AdaptiveController(str(msg.get("preset") or cfg.stream_preset), max_fps, max_w)
            self.mode = str(msg.get("mode") or "auto")
            g = self.a.grabber
            g.set_monitor(idx)
            g.set_fps(max_fps)
            g.acquire()
            self.a.input.set_monitor(idx)
            self.active = True
            self._rtc_ok.clear()
            data: dict = {"monitors": mons, "monitor": idx, "preset": self.ctl.preset}
            self.transport = "ws"
            if self.mode in ("auto", "webrtc") and HAVE_RTC:
                try:
                    self.rtc = RtcVideoStream(g, self.ctl, self.params, list(cfg.ice_servers), cfg.stream_codec,
                                              self._rtc_failed, self._rtc_ok.set)
                    data["offer"] = await self.rtc.create_offer()
                    self.transport = "webrtc"
                    self._tasks.append(asyncio.create_task(self._rtc_watchdog()))
                except Exception as e:
                    log.warning("webrtc offer failed (%s); using WSS", e)
                    if self.rtc is not None:
                        await self.rtc.close()
                    self.rtc = None
            if self.transport == "ws":
                self._start_ws()
            data["transport"] = self.transport
            self._tasks += [asyncio.create_task(self._tick()), asyncio.create_task(self._cursor())]
            return data

    def _start_ws(self) -> None:
        self.ws = WsVideoStream(self.s, self.a.grabber, self.ctl, self.params)
        self.ws.start()

    async def stop(self) -> None:
        async with self._lock:
            await self._stop_locked()

    async def _stop_locked(self) -> None:
        if not self.active:
            return
        self.active = False
        for t in self._tasks:
            t.cancel()
        self._tasks.clear()
        if self.ws:
            await self.ws.stop()
            self.ws = None
        if self.rtc:
            await self.rtc.close()
            self.rtc = None
        self.a.grabber.release()

    # --- signalling -------------------------------------------------------------------------------
    async def on_answer(self, msg: dict) -> None:
        if self.rtc is None:
            return
        try:
            await self.rtc.set_answer(str(msg.get("sdp", "")))
        except Exception as e:
            log.warning("bad rtc answer: %s", e)
            await self._fallback(f"bad_answer: {e}")

    async def on_ice(self, msg: dict) -> None:
        if self.rtc is not None:
            try:
                await self.rtc.add_ice(msg)
            except Exception:
                log.debug("ice candidate rejected", exc_info=True)

    async def on_fallback(self, msg: dict) -> None:
        await self._fallback(str(msg.get("reason", "phone_requested")))

    def _rtc_failed(self, reason: str) -> None:
        if self.active and self.transport == "webrtc":
            asyncio.get_running_loop().create_task(self._fallback(reason))

    async def _rtc_watchdog(self) -> None:
        try:
            await asyncio.wait_for(self._rtc_ok.wait(), RTC_CONNECT_TIMEOUT)
        except asyncio.TimeoutError:
            await self._fallback("webrtc_timeout")

    async def _fallback(self, reason: str) -> None:
        async with self._lock:
            if not self.active or self.transport != "webrtc":
                return
            if self.mode == "webrtc":
                await self.s.send({"t": "screen.error", "reason": reason})
                return
            log.info("falling back to WSS video (%s)", reason)
            if self.rtc:
                await self.rtc.close()
                self.rtc = None
            self.transport = "ws"
            self._start_ws()
        await self.s.send({"t": "screen.transport", "transport": "ws", "reason": reason})

    # --- live changes ---------------------------------------------------------------------------------
    async def config(self, msg: dict) -> dict:
        if not self.active:
            raise ActionError("not_streaming")
        if "preset" in msg:
            self.ctl.set_preset(str(msg["preset"]))
        if "max_fps" in msg:
            self.ctl.max_fps = max(5, min(int(msg["max_fps"]), self.a.cfg.get().stream_max_fps))
            self.a.grabber.set_fps(self.ctl.max_fps)
        if "max_width" in msg:
            self.ctl.max_width = max(480, min(int(msg["max_width"]), self.a.cfg.get().stream_max_width))
        if "viewport" in msg:
            self.params.viewport = capture.parse_viewport(msg["viewport"])
        if "monitor" in msg:
            idx = int(msg["monitor"])
            if idx in [m["index"] for m in self.a.monitors()]:
                self.params.monitor = idx
                self.a.grabber.set_monitor(idx)
                self.a.input.set_monitor(idx)
        return {"monitor": self.params.monitor, "preset": self.ctl.preset}

    # --- periodic publishers ------------------------------------------------------------------------------
    async def _tick(self) -> None:
        while True:
            await asyncio.sleep(1.0)
            sample, extra = NetSample(), {}
            try:
                if self.transport == "webrtc" and self.rtc:
                    sample, extra = await self.rtc.sample()
                    if self.rtc.pc is not None and self.rtc.pc.connectionState == "connected":
                        self.ctl.update(sample)
                elif self.ws:
                    sample = self.ws.sample
                    extra = {"kbps": self.ws.kbps}
                    self.ctl.update(sample)
            except Exception:
                log.debug("stats", exc_info=True)
            lvl = self.ctl.level
            size = self.ws.size if self.ws else (0, 0)
            await self.s.send({"t": "screen.stats", "transport": self.transport, "level": self.ctl.idx,
                               "w": size[0] or lvl.width, "fps": lvl.fps, "kbps": extra.get("kbps", 0),
                               "rtt": round(sample.rtt_ms), "loss": round(sample.loss, 3),
                               "capture_error": self.a.grabber.error})

    async def _cursor(self) -> None:
        last = None
        last_image = None
        artwork_available = True
        while True:
            await asyncio.sleep(1 / 30)
            try:
                backend = self.a.input.b
                vis, shape = backend.cursor_state()
                x, y = backend.cursor_pos()
                mon = next((m for m in self.a.monitors() if m["index"] == self.params.monitor), None)
                if mon is None:
                    continue
                nx = (x - mon["left"]) / max(mon["width"] - 1, 1)
                ny = (y - mon["top"]) / max(mon["height"] - 1, 1)
                cur = (round(nx, 7), round(ny, 7), shape, vis)
                if cur != last:
                    message = {"t": "cursor", "x": cur[0], "y": cur[1], "s": shape, "v": vis}
                    if artwork_available:
                        try:
                            from ..control.win32 import cursor_image, fallback_cursor_image
                            artwork = cursor_image() or fallback_cursor_image()
                            if artwork != last_image:
                                message["image"] = artwork
                                last_image = artwork
                        except Exception:
                            artwork_available = False
                            from ..control.win32 import fallback_cursor_image
                            message["image"] = fallback_cursor_image()
                            log.info("Native cursor artwork unavailable; using the fallback arrow")
                    await self.s.send(message)
                    last = cur
            except asyncio.CancelledError:
                raise
            except Exception:
                log.debug("cursor", exc_info=True)
                await asyncio.sleep(0.5)
