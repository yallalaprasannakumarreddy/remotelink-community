from remotelink_agent.control.win32 import cursor_rgba_from_backgrounds


def test_cursor_rgba_reconstructs_transparent_and_opaque_pixels():
    black_background = bytes((0, 0, 0, 0, 0, 0))
    white_background = bytes((255, 255, 255, 0, 0, 0))

    rgba = cursor_rgba_from_backgrounds(black_background, white_background)

    assert rgba == bytes((0, 0, 0, 0, 0, 0, 0, 255))


def test_cursor_rgba_recovers_partial_alpha_color():
    rgba = cursor_rgba_from_backgrounds(bytes((128, 0, 0)), bytes((255, 127, 127)))

    assert rgba == bytes((255, 0, 0, 128))


def test_cursor_rgba_preserves_float_rounding_at_channel_boundaries():
    rgba = cursor_rgba_from_backgrounds(bytes((98, 246, 93)), bytes((224, 233, 255)))

    assert rgba == bytes((152, 255, 145, 163))

