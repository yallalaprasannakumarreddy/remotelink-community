package com.remotelink.remote

import kotlin.math.abs
import kotlin.math.max

/** Geometry helpers used by the direct-touch remote screen. */
object ScreenTouchMath {
    const val AXIS_NONE = 0
    const val AXIS_VERTICAL = 1
    const val AXIS_HORIZONTAL = 2

    fun inside(x: Float, y: Float, left: Float, top: Float, width: Float, height: Float): Boolean =
        width > 0f && height > 0f && x >= left && y >= top && x < left + width && y < top + height

    fun map(x: Float, y: Float, left: Float, top: Float, width: Float, height: Float, viewport: Viewport): Pair<Float, Float> =
        ViewportMath.pictureToMonitor(viewport, ((x - left) / width).coerceIn(0f, 1f), ((y - top) / height).coerceIn(0f, 1f))

    /** Lock to horizontal only when horizontal travel is clearly dominant; otherwise use vertical scroll. */
    fun scrollAxis(dx: Float, dy: Float, slop: Float): Int {
        if (max(abs(dx), abs(dy)) <= slop) return AXIS_NONE
        return if (abs(dx) > abs(dy) * 1.5f) AXIS_HORIZONTAL else AXIS_VERTICAL
    }

    fun transformStarted(panDistance: Float, distanceChange: Float, slop: Float): Boolean =
        panDistance > slop || abs(distanceChange) > slop
}
