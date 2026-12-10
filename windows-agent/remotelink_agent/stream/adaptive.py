"""Adaptive quality controller: trades resolution / frame rate / quality against loss, RTT and send back-pressure."""
from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Level:
    width: int
    fps: int
    kbps: int
    quality: int  # JPEG quality used by the WSS transport


LADDER = (
    Level(480, 8, 250, 35), Level(640, 12, 450, 45), Level(854, 15, 800, 55), Level(1024, 20, 1300, 60),
    Level(1280, 24, 2200, 65), Level(1280, 30, 3200, 70), Level(1600, 30, 5000, 75), Level(1920, 30, 8000, 82),
)
# preset -> (start index, lowest allowed, highest allowed)
PRESETS = {"auto": (4, 0, 7), "high": (7, 5, 7), "balanced": (5, 2, 5), "low_latency": (3, 1, 4), "data_saver": (1, 0, 2)}


@dataclass
class NetSample:
    loss: float = 0.0  # 0..1 fraction lost
    rtt_ms: float = 0.0
    backlog_ms: float = 0.0  # how much longer than the frame interval a send took (WSS transport)


class AdaptiveController:
    def __init__(self, preset: str = "auto", max_fps: int = 30, max_width: int = 1920, clock=time.monotonic) -> None:
        self._clock = clock
        self.max_fps, self.max_width = max_fps, max_width
        self.set_preset(preset)

    def set_preset(self, preset: str) -> None:
        self.preset = preset if preset in PRESETS else "auto"
        self.start, self.lo, self.hi = PRESETS[self.preset]
        self.idx = self.start
        self._last_change = self._clock()
        self._good_since: float | None = None

    @property
    def level(self) -> Level:
        base = LADDER[self.idx]
        return Level(min(base.width, self.max_width), min(base.fps, self.max_fps), base.kbps, base.quality)

    def update(self, s: NetSample) -> Level:
        now = self._clock()
        bad = s.loss > 0.05 or s.rtt_ms > 450 or s.backlog_ms > 250
        good = s.loss < 0.01 and s.rtt_ms < 150 and s.backlog_ms < 40
        if bad:
            self._good_since = None
            if now - self._last_change >= 1.5:
                self.idx = max(self.lo, self.idx - (2 if s.loss > 0.15 or s.backlog_ms > 600 else 1))
                self._last_change = now
        elif good:
            if self._good_since is None:
                self._good_since = now
            elif now - self._good_since >= 8 and now - self._last_change >= 6:
                self.idx = min(self.hi, self.idx + 1)
                self._last_change = self._good_since = now
        else:
            self._good_since = None
        self.idx = max(self.lo, min(self.hi, self.idx))
        return self.level
