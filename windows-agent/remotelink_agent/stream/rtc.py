"""WebRTC screen video (aiortc). The laptop is the offerer/sender; the phone answers. Signalling travels over the
authenticated, encrypted control channel. Falls back to WSS-JPEG (see manager.py) if ICE/DTLS cannot connect."""
from __future__ import annotations

import asyncio
import fractions
import logging
import time
from typing import Callable

import av
import numpy as np

from . import capture
from .adaptive import AdaptiveController, NetSample

try:
    from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCRtpSender, RTCSessionDescription, VideoStreamTrack
    from aiortc.codecs import h264 as _h264, vpx as _vpx
    from aiortc.sdp import candidate_from_sdp
    HAVE_RTC = True
except Exception:  # aiortc not installed: WSS transport only
    HAVE_RTC = False
    VideoStreamTrack = object  # type: ignore[assignment,misc]

log = logging.getLogger(__name__)
CLOCK = 90000
TB = fractions.Fraction(1, CLOCK)


class StreamParams:
    def __init__(self, monitor: int = 1, viewport=(0.0, 0.0, 1.0, 1.0)) -> None:
        self.monitor, self.viewport = monitor, viewport


def _tune_codec_limits() -> None:
    """aiortc caps bitrate at 3 Mbps (too low for crisp text). The receiver's REMB still steers the real rate."""
    for mod in (_h264, _vpx):
        mod.MIN_BITRATE, mod.DEFAULT_BITRATE, mod.MAX_BITRATE = 150_000, 1_500_000, 8_000_000


def _has_encoder(name: str) -> bool:
    """Return whether this FFmpeg build registers the requested encoder."""
    try:
        av.Codec(name, "w")
    except Exception:
        # PyAV versions expose codec lookup failures through different exception classes.
        return False
    return True


class ScreenTrack(VideoStreamTrack):  # type: ignore[misc,valid-type]
    kind = "video"

    def __init__(self, grabber: capture.ScreenGrabber, ctl: AdaptiveController, params: StreamParams) -> None:
        super().__init__()
        self._g, self._ctl, self._p = grabber, ctl, params
        self._last_id, self._arr = 0, None
        self._t0: float | None = None
        self._ts = 0
        self.frames = 0

    async def _pace(self) -> int:
        now = time.time()
        if self._t0 is None:
            self._t0, self._ts = now, 0
            return 0
        self._ts += int(CLOCK / max(1, self._ctl.level.fps))
        wait = self._t0 + self._ts / CLOCK - now
        if wait > 0:
            await asyncio.sleep(wait)
        elif wait < -0.5:  # fell behind (stall / sleep): resync the clock instead of bursting
            self._t0, self._ts = now, self._ts
            self._t0 = now - self._ts / CLOCK
        return self._ts

    def _build(self) -> "av.VideoFrame":
        fr = self._g.wait_frame(self._last_id, timeout=0.25)
        if fr is not None:
            self._last_id, self._arr = fr.id, fr.arr
        arr = self._arr
        if arr is None:
            arr = np.zeros((360, 640, 4), dtype=np.uint8)
            arr[..., 3] = 255
        arr = capture.crop_viewport(arr, self._p.viewport)
        w, h = capture.fit_size(arr.shape[1], arr.shape[0], self._ctl.level.width)
        vf = av.VideoFrame.from_ndarray(np.ascontiguousarray(arr), format="bgra")
        return vf.reformat(width=w, height=h, format="yuv420p")

    async def recv(self):
        pts = await self._pace()
        vf = await asyncio.get_running_loop().run_in_executor(None, self._build)
        vf.pts, vf.time_base = pts, TB
        self.frames += 1
        return vf


class RtcVideoStream:
    def __init__(self, grabber, ctl: AdaptiveController, params: StreamParams, ice_servers: list[str], codec: str,
                 on_failed: Callable[[str], None], on_connected: Callable[[], None]) -> None:
        self.grabber, self.ctl, self.params = grabber, ctl, params
        self.ice_servers, self.codec = ice_servers, codec
        self.on_failed, self.on_connected = on_failed, on_connected
        self.pc = None
        self.track: ScreenTrack | None = None
        self.codec_name = ""
        self._bytes, self._bytes_t = 0, time.monotonic()
        self._closed = False

    def _codec_order(self) -> list[str]:
        if self.codec == "h264":
            return ["video/H264"]
        if self.codec == "vp8":
            return ["video/VP8"]
        # aiortc's H.264 encoder requires libx264. Prefer VP8 when this FFmpeg
        # build omits it (for example, an LGPL-only build).
        if not _has_encoder("libx264"):
            return ["video/VP8"]
        # H.264 is advertised as level 3.1 by aiortc (<= 1280x720); wider streams use VP8 which has no such limit.
        return ["video/H264", "video/VP8"] if self.ctl.max_width <= 1280 else ["video/VP8", "video/H264"]

    async def create_offer(self) -> str:
        if not HAVE_RTC:
            raise RuntimeError("aiortc is not installed")
        if self.codec == "h264" and not _has_encoder("libx264"):
            raise RuntimeError(
                "H.264 screen streaming is unavailable because this FFmpeg build has no libx264 encoder; "
                "switch the stream codec to VP8."
            )
        _tune_codec_limits()
        cfg = RTCConfiguration(iceServers=[RTCIceServer(urls=u) for u in self.ice_servers])
        self.pc = pc = RTCPeerConnection(configuration=cfg)
        self.track = ScreenTrack(self.grabber, self.ctl, self.params)
        sender = pc.addTrack(self.track)
        caps = RTCRtpSender.getCapabilities("video").codecs
        prefs = [c for m in self._codec_order() for c in caps if c.mimeType.lower() == m.lower()]
        if prefs:
            next(t for t in pc.getTransceivers() if t.sender == sender).setCodecPreferences(prefs)

        @pc.on("connectionstatechange")
        async def _state() -> None:
            st = pc.connectionState
            log.info("webrtc state: %s", st)
            if st == "connected":
                self.on_connected()
            elif st in ("failed", "closed") and not self._closed:
                self.on_failed(f"webrtc_{st}")

        try:  # gathering waits on STUN servers; never let an unreachable one stall screen.start
            await asyncio.wait_for(pc.setLocalDescription(await pc.createOffer()), 6.0)
        except asyncio.TimeoutError as e:
            raise RuntimeError("ICE gathering timed out (STUN unreachable?)") from e
        return pc.localDescription.sdp

    async def set_answer(self, sdp: str) -> None:
        await self.pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="answer"))
        for t in self.pc.getTransceivers():
            try:
                self.codec_name = (t.currentDirection and t.sender._RTCRtpSender__encoder.__class__.__name__) or ""
            except Exception:
                self.codec_name = ""

    async def add_ice(self, c: dict) -> None:
        cand = candidate_from_sdp(str(c["candidate"]).split(":", 1)[-1])
        cand.sdpMid, cand.sdpMLineIndex = c.get("sdpMid"), c.get("sdpMLineIndex")
        await self.pc.addIceCandidate(cand)

    async def sample(self) -> tuple[NetSample, dict]:
        loss = rtt = 0.0
        sent = self._bytes
        if self.pc is not None and self.pc.connectionState == "connected":
            for s in (await self.pc.getStats()).values():
                if s.type == "remote-inbound-rtp":
                    loss = max(loss, float(getattr(s, "fractionLost", 0) or 0))
                    rtt = max(rtt, float(getattr(s, "roundTripTime", 0) or 0) * 1000)
                elif s.type == "outbound-rtp":
                    sent = int(getattr(s, "bytesSent", 0) or 0)
        now = time.monotonic()
        kbps = int((sent - self._bytes) * 8 / 1000 / max(now - self._bytes_t, 0.001)) if sent >= self._bytes else 0
        self._bytes, self._bytes_t = sent, now
        return NetSample(loss=loss, rtt_ms=rtt), {"kbps": kbps, "frames": self.track.frames if self.track else 0}

    async def close(self) -> None:
        self._closed = True
        if self.track is not None:
            self.track.stop()
        if self.pc is not None:
            try:
                await self.pc.close()
            except Exception:
                log.debug("pc close", exc_info=True)
            self.pc = None
