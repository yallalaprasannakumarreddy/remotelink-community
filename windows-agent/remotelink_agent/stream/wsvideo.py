"""WSS transport: JPEG frames over the encrypted control channel. Works through any NAT/firewall/tunnel."""
from __future__ import annotations

import asyncio
import logging
import struct
import time

from . import capture
from .adaptive import AdaptiveController, NetSample

log = logging.getLogger(__name__)
FRAME_LAPTOP = 0x10  # payload: u8 type | u32 seq | u16 w | u16 h | jpeg


class WsVideoStream:
    def __init__(self, session, grabber, ctl: AdaptiveController, params) -> None:
        self.session, self.grabber, self.ctl, self.params = session, grabber, ctl, params
        self._task: asyncio.Task | None = None
        self.sample = NetSample()
        self.kbps = 0
        self.size = (0, 0)
        self._acc_bytes, self._acc_t = 0, time.monotonic()

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="ws-video")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None

    async def _run(self) -> None:
        loop = asyncio.get_running_loop()
        seq, last_id = 0, 0
        await asyncio.sleep(0.15)  # let the phone process the screen.start response first
        while True:
            t0 = time.perf_counter()
            lvl = self.ctl.level
            fr = await loop.run_in_executor(None, self.grabber.wait_frame, last_id, 0.5)
            if fr is None:
                continue
            last_id = fr.id
            jpeg, w, h = await loop.run_in_executor(None, capture.encode_jpeg, fr.arr, self.params.viewport,
                                                    lvl.width, lvl.quality)
            payload = struct.pack(">BIHH", FRAME_LAPTOP, seq & 0xFFFFFFFF, w, h) + jpeg
            ts = time.perf_counter()
            await self.session.send_binary(payload)
            send_ms = (time.perf_counter() - ts) * 1000
            seq += 1
            self.size = (w, h)
            interval = 1000.0 / lvl.fps
            self.sample = NetSample(rtt_ms=self.session.rtt_ms or 0.0, backlog_ms=max(0.0, send_ms - interval))
            self._acc_bytes += len(payload)
            now = time.monotonic()
            if now - self._acc_t >= 1.0:
                self.kbps = int(self._acc_bytes * 8 / 1000 / (now - self._acc_t))
                self._acc_bytes, self._acc_t = 0, now
            await asyncio.sleep(max(0.0, interval / 1000 - (time.perf_counter() - t0)))
