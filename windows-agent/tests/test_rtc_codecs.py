import asyncio
from types import SimpleNamespace

import pytest

from remotelink_agent.stream import rtc


def make_stream(codec: str = "auto", max_width: int = 1280) -> rtc.RtcVideoStream:
    return rtc.RtcVideoStream(
        grabber=None,
        ctl=SimpleNamespace(max_width=max_width),
        params=None,
        ice_servers=[],
        codec=codec,
        on_failed=lambda _reason: None,
        on_connected=lambda: None,
    )


@pytest.mark.parametrize("max_width", [1280, 1920])
def test_auto_uses_vp8_only_when_libx264_is_unavailable(monkeypatch, max_width):
    monkeypatch.setattr(rtc, "_has_encoder", lambda name: name != "libx264")

    assert make_stream(max_width=max_width)._codec_order() == ["video/VP8"]


def test_auto_preserves_h264_first_for_narrow_streams_when_available(monkeypatch):
    monkeypatch.setattr(rtc, "_has_encoder", lambda _name: True)

    assert make_stream(max_width=1280)._codec_order() == ["video/H264", "video/VP8"]


def test_auto_preserves_vp8_first_for_wide_streams_when_available(monkeypatch):
    monkeypatch.setattr(rtc, "_has_encoder", lambda _name: True)

    assert make_stream(max_width=1920)._codec_order() == ["video/VP8", "video/H264"]


def test_explicit_vp8_does_not_probe_h264(monkeypatch):
    def fail_if_probed(_name):
        raise AssertionError("VP8 selection should not probe the H.264 encoder")

    monkeypatch.setattr(rtc, "_has_encoder", fail_if_probed)

    assert make_stream(codec="vp8")._codec_order() == ["video/VP8"]


def test_explicit_h264_fails_clearly_without_libx264(monkeypatch):
    monkeypatch.setattr(rtc, "_has_encoder", lambda _name: False)
    stream = make_stream(codec="h264")

    with pytest.raises(RuntimeError, match="no libx264 encoder.*switch the stream codec to VP8"):
        asyncio.run(stream.create_offer())

    assert stream.pc is None
