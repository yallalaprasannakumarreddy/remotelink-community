"""Screen capture (mss / GDI) with change detection, plus crop / scale / JPEG helpers shared by both transports."""
from __future__ import annotations

import io
import logging
import threading
import time
import zlib
from dataclasses import dataclass

import numpy as np

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Frame:
    id: int
    ts: float
    arr: np.ndarray  # BGRA, shape (h, w, 4)


def new_mss():
    """mss renamed its factory (mss.mss -> mss.MSS) in recent releases; support both."""
    import mss

    return getattr(mss, "MSS", None)() if hasattr(mss, "MSS") else mss.mss()


def list_monitors() -> list[dict]:
    with new_mss() as sct:
        return [{"index": i, "left": m["left"], "top": m["top"], "width": m["width"], "height": m["height"],
                 "primary": i == 1} for i, m in enumerate(sct.monitors) if i >= 1]


class MssSource:
    """Created and used inside the grabber thread (GDI handles are thread-affine)."""

    def __init__(self) -> None:
        self._sct = new_mss()

    def grab(self, monitor: int) -> np.ndarray:
        mons = self._sct.monitors
        shot = self._sct.grab(mons[monitor if 1 <= monitor < len(mons) else 1])
        return np.frombuffer(shot.bgra, dtype=np.uint8).reshape(shot.height, shot.width, 4)

    def close(self) -> None:
        self._sct.close()


class SyntheticSource:
    """Moving test pattern; used by tests and `--selftest`."""

    def __init__(self, width: int = 1280, height: int = 720) -> None:
        self.w, self.h, self.n = width, height, 0
        self._base = np.zeros((height, width, 4), dtype=np.uint8)
        self._base[..., 0] = np.linspace(0, 255, width, dtype=np.uint8)[None, :]
        self._base[..., 1] = np.linspace(0, 255, height, dtype=np.uint8)[:, None]
        self._base[..., 3] = 255

    def grab(self, monitor: int) -> np.ndarray:
        self.n += 1
        a = self._base.copy()
        x = (self.n * 12) % (self.w - 80)
        a[100:180, x:x + 80, :3] = 255
        return a

    def close(self) -> None:
        pass


class ScreenGrabber:
    """Reference-counted capture thread publishing the latest frame. Idle screens are captured at <=5 fps and a
    new frame id is only published when the picture changed (or once per second as keep-alive)."""

    def __init__(self, source_factory=MssSource) -> None:
        self._factory = source_factory
        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._frame: Frame | None = None
        self._id = 0
        self._refs = 0
        self._force = False
        self.monitor = 1
        self.fps = 30
        self.error: str | None = None

    def acquire(self) -> None:
        with self._cond:
            self._refs += 1
            if self._refs == 1:
                self._stop.clear()
                self._thread = threading.Thread(target=self._run, name="screen-grabber", daemon=True)
                self._thread.start()

    def release(self) -> None:
        with self._cond:
            self._refs = max(0, self._refs - 1)
            if self._refs:
                return
            self._stop.set()
            self._cond.notify_all()
            t = self._thread
        if t:
            t.join(timeout=2)
        self._frame = None

    def set_monitor(self, index: int) -> None:
        if index != self.monitor:
            self.monitor = index
            self._force = True

    def set_fps(self, fps: int) -> None:
        self.fps = max(1, min(60, fps))

    def latest(self) -> Frame | None:
        return self._frame

    def wait_frame(self, after_id: int, timeout: float) -> Frame | None:
        with self._cond:
            self._cond.wait_for(lambda: self._stop.is_set() or (self._frame is not None and self._frame.id > after_id),
                                timeout)
            f = self._frame
            return f if f is not None and f.id > after_id else None

    def _run(self) -> None:
        src, last_sig, last_pub, last_change = None, None, 0.0, time.monotonic()
        while not self._stop.is_set():
            t0 = time.perf_counter()
            try:
                if src is None:
                    src = self._factory()
                arr = src.grab(self.monitor)
                self.error = None
            except Exception as e:  # e.g. secure desktop / UAC prompt / display change
                self.error = f"{type(e).__name__}: {e}"
                try:
                    if src is not None:
                        src.close()
                except Exception:
                    pass
                src = None
                self._stop.wait(0.5)
                continue
            sig = zlib.crc32(arr[::8, ::8].tobytes())
            now = time.monotonic()
            changed = sig != last_sig or self._force
            if changed:
                last_sig, last_change, self._force = sig, now, False
            if changed or now - last_pub >= 1.0:
                last_pub = now
                with self._cond:
                    self._id += 1
                    self._frame = Frame(self._id, time.time(), arr)
                    self._cond.notify_all()
            fps = self.fps if now - last_change < 2.0 else min(self.fps, 5)
            self._stop.wait(max(0.0, 1.0 / fps - (time.perf_counter() - t0)))
        try:
            if src is not None:
                src.close()
        except Exception:
            pass


def parse_viewport(v) -> tuple[float, float, float, float]:
    """[x, y, w, h] normalised to the monitor; anything invalid means the full screen."""
    try:
        x, y, w, h = (float(t) for t in (v if not isinstance(v, dict) else (v["x"], v["y"], v["w"], v["h"])))
    except Exception:
        return (0.0, 0.0, 1.0, 1.0)
    w, h = max(0.05, min(1.0, w)), max(0.05, min(1.0, h))
    return (max(0.0, min(1.0 - w, x)), max(0.0, min(1.0 - h, y)), w, h)


def crop_viewport(arr: np.ndarray, vp: tuple[float, float, float, float]) -> np.ndarray:
    if vp == (0.0, 0.0, 1.0, 1.0):
        return arr
    h_, w_ = arr.shape[:2]
    x0, y0 = int(vp[0] * w_), int(vp[1] * h_)
    x1, y1 = max(x0 + 16, int((vp[0] + vp[2]) * w_)), max(y0 + 16, int((vp[1] + vp[3]) * h_))
    return arr[y0:y1, x0:x1]


def fit_size(src_w: int, src_h: int, max_w: int) -> tuple[int, int]:
    scale = min(1.0, max_w / max(src_w, 1))
    return max(2, int(src_w * scale) & ~1), max(2, int(src_h * scale) & ~1)


def encode_jpeg(arr: np.ndarray, vp: tuple[float, float, float, float], max_w: int, quality: int) -> tuple[bytes, int, int]:
    from PIL import Image

    arr = crop_viewport(arr, vp)
    h, w = arr.shape[:2]
    tw, th = fit_size(w, h, max_w)
    img = Image.frombuffer("RGBA", (w, h), np.ascontiguousarray(arr), "raw", "BGRA", 0, 1)
    if (tw, th) != (w, h):
        img = img.resize((tw, th), Image.BILINEAR)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=int(quality), subsampling=0 if quality >= 80 else 2)
    return buf.getvalue(), tw, th
