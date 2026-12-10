package com.remotelink.remote

import kotlin.math.max
import kotlin.math.min

/** Visible part of the laptop screen, normalised to the monitor (the laptop crops before encoding = real zoom). */
data class Viewport(val x: Float = 0f, val y: Float = 0f, val w: Float = 1f, val h: Float = 1f) {
    fun clamped(): Viewport = ViewportMath.clamp(this)
}

/**
 * Pure geometry of the remote-screen viewer (no Android types, unit-tested off-device).
 * All coordinates are normalised to the monitor: (0,0) top-left, (1,1) bottom-right. A [Viewport] is the part of the
 * monitor currently shown; the laptop crops to it before encoding, so zoomed text stays sharp.
 */
object ViewportMath {
    const val MIN_FRACTION = 0.08f  // 12.5x

    fun clamp(v: Viewport): Viewport {
        val w = v.w.coerceIn(MIN_FRACTION, 1f)
        val h = v.h.coerceIn(MIN_FRACTION, 1f)
        return Viewport(v.x.coerceIn(0f, 1f - w), v.y.coerceIn(0f, 1f - h), w, h)
    }

    /** Zoom by [zoom] (>1 = in) keeping the monitor point under (au, av) - given as 0..1 inside the picture - fixed, then pan by (pu, pv) picture fractions. */
    fun zoomPan(vp: Viewport, zoom: Float, au: Float, av: Float, pu: Float, pv: Float): Viewport {
        val f = (vp.w / zoom).coerceIn(MIN_FRACTION, 1f)
        val focusX = vp.x + au * vp.w
        val focusY = vp.y + av * vp.h
        return clamp(Viewport(focusX - au * f - pu * vp.w, focusY - av * f - pv * vp.h, f, f))
    }

    /** Where, in 0..1 picture coordinates, a monitor point appears for the given viewport. */
    fun monitorToPicture(vp: Viewport, mx: Float, my: Float): Pair<Float, Float> = ((mx - vp.x) / vp.w) to ((my - vp.y) / vp.h)

    fun pictureToMonitor(vp: Viewport, u: Float, v: Float): Pair<Float, Float> = (vp.x + u.coerceIn(0f, 1f) * vp.w) to (vp.y + v.coerceIn(0f, 1f) * vp.h)

    /**
     * Instant on-phone preview while the laptop catches up: the frame on screen still shows [frame], the user wants [target].
     * Returns (scaleX, scaleY, translateX, translateY) to apply to the picture rectangle with its origin at the top-left,
     * translations in picture-width/height units.
     */
    fun preview(frame: Viewport, target: Viewport): FloatArray {
        val sx = frame.w / target.w
        val sy = frame.h / target.h
        return floatArrayOf(sx, sy, (frame.x - target.x) / target.w, (frame.y - target.y) / target.h)
    }

    /** Largest rectangle with the given aspect that fits (w,h): returns left, top, width, height. */
    fun fit(w: Float, h: Float, aspect: Float): FloatArray {
        val cw: Float
        val ch: Float
        if (w / h > aspect) { ch = h; cw = h * aspect } else { cw = w; ch = w / aspect }
        return floatArrayOf((w - cw) / 2f, (h - ch) / 2f, cw, ch)
    }

    /** Zoom level (1 = whole screen) for the "Fit screen" badge. */
    fun zoomLevel(vp: Viewport): Float = 1f / max(min(vp.w, vp.h), MIN_FRACTION)

    /** Double-tap helper: whole screen -> 2.5x around the tap, anything else -> whole screen. */
    fun toggleZoom(vp: Viewport, au: Float, av: Float): Viewport =
        if (vp.w < 0.999f) Viewport() else zoomPan(vp, 2.5f, au, av, 0f, 0f)
}
