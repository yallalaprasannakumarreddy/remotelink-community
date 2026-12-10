from __future__ import annotations

from io import BytesIO

import av


def main() -> None:
    assert av.__version__ == "19.0.2", av.__version__
    encoder = av.codec.Codec("libvpx", "w")
    assert encoder.name == "libvpx"
    try:
        av.codec.Codec("libx264", "w")
    except av.codec.codec.UnknownCodecError:
        pass
    else:
        raise AssertionError("GPL libx264 encoder unexpectedly exists")
    try:
        av.codec.Codec("libx265", "w")
    except av.codec.codec.UnknownCodecError:
        pass
    else:
        raise AssertionError("GPL libx265 encoder unexpectedly exists")

    encoded = BytesIO()
    with av.open(encoded, mode="w", format="webm") as container:
        stream = container.add_stream("libvpx", rate=10)
        stream.width = 64
        stream.height = 64
        stream.pix_fmt = "yuv420p"
        frame = av.VideoFrame(64, 64, "yuv420p")
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)

    encoded.seek(0)
    with av.open(encoded, mode="r", format="webm") as container:
        frames = list(container.decode(video=0))
    assert len(frames) == 1, f"expected one decoded VP8 frame, got {len(frames)}"
    print(f"PyAV {av.__version__}: libvpx encode/decode passed")


if __name__ == "__main__":
    main()
