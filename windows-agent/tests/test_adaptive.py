from remotelink_agent.stream import capture
from remotelink_agent.stream.adaptive import LADDER, AdaptiveController, NetSample

from PIL import Image


def make(preset="auto"):
    t = [0.0]
    return AdaptiveController(preset, clock=lambda: t[0]), t


def test_steps_down_on_loss_and_up_when_stable():
    c, t = make()
    start = c.idx
    t[0] += 2
    c.update(NetSample(loss=0.08, rtt_ms=100))
    assert c.idx == start - 1
    t[0] += 2
    c.update(NetSample(loss=0.2, rtt_ms=100))
    assert c.idx == start - 3  # severe loss steps down by two
    for _ in range(100):  # recovery is deliberately slow: one step per ~8 s of clean network
        t[0] += 1
        c.update(NetSample(loss=0.0, rtt_ms=40))
    assert c.idx == c.hi


def test_bounds_and_user_caps():
    c, t = make("data_saver")
    for _ in range(20):
        t[0] += 2
        c.update(NetSample(loss=0.5, rtt_ms=900))
    assert c.idx == c.lo == 0
    c2 = AdaptiveController("high", max_fps=15, max_width=1280)
    assert c2.level.fps == 15 and c2.level.width == 1280
    assert LADDER[c2.idx].width == 1920


def test_viewport_and_sizes():
    assert capture.parse_viewport([0.9, 0.9, 0.5, 0.5]) == (0.5, 0.5, 0.5, 0.5)
    assert capture.parse_viewport("junk") == (0.0, 0.0, 1.0, 1.0)
    arr = Image.new("RGBA", (1600, 900), (0, 0, 0, 255))
    assert capture.crop_viewport(arr, (0.5, 0.5, 0.5, 0.5)).size == (800, 450)
    assert capture.fit_size(1600, 900, 1280) == (1280, 720)
    assert capture.fit_size(800, 450, 1280) == (800, 450)  # never upscales
    jpeg, w, h = capture.encode_jpeg(arr, (0, 0, 1, 1), 640, 50)
    assert jpeg[:2] == b"\xff\xd8" and (w, h) == (640, 360)
