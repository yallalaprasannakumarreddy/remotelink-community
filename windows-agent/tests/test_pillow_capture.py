from types import SimpleNamespace

from PIL import Image

from remotelink_agent.stream import capture


def test_mss_bgra_capture_becomes_rgba(monkeypatch):
    shot = SimpleNamespace(width=1, height=1, bgra=bytes((10, 20, 30, 255)))

    class FakeMss:
        monitors = [None, {"left": 0, "top": 0, "width": 1, "height": 1}]

        def grab(self, monitor):
            return shot

        def close(self):
            pass

    monkeypatch.setattr(capture, "new_mss", lambda: FakeMss())
    source = capture.MssSource()
    try:
        assert source.grab(1).getpixel((0, 0)) == (30, 20, 10, 255)
    finally:
        source.close()


def test_synthetic_capture_has_rgba_pixels_and_motion():
    source = capture.SyntheticSource(160, 120)
    first = source.grab(1)
    second = source.grab(1)

    assert first.mode == "RGBA"
    assert first.size == (160, 120)
    assert first.getpixel((13, 100)) == (255, 255, 255, 255)
    assert first.tobytes() != second.tobytes()


def test_crop_and_jpeg_work_with_pillow_images():
    image = Image.new("RGBA", (1600, 900), (20, 40, 80, 255))
    crop = capture.crop_viewport(image, (0.5, 0.5, 0.5, 0.5))

    assert crop.size == (800, 450)
    jpeg, width, height = capture.encode_jpeg(image, (0.0, 0.0, 1.0, 1.0), 640, 50)
    assert jpeg[:2] == b"\xff\xd8"
    assert (width, height) == (640, 360)

