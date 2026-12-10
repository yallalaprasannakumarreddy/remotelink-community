from types import SimpleNamespace
import sys

from PIL import Image

from remotelink_agent.stream.adaptive import AdaptiveController
from remotelink_agent.stream.capture import Frame
from remotelink_agent.stream.rtc import ScreenTrack, StreamParams


def test_windows_stream_runtime_does_not_import_numpy():
    assert "numpy" not in sys.modules


def test_rtc_frame_build_uses_pillow_without_numpy():
    captured = Image.new("RGBA", (800, 450), (12, 34, 56, 255))
    grabber = SimpleNamespace(wait_frame=lambda after_id, timeout: Frame(1, 1.0, captured))
    track = ScreenTrack(grabber, AdaptiveController("high"), StreamParams())

    frame = track._build()

    assert (frame.width, frame.height) == (800, 450)
    assert frame.format.name == "yuv420p"

