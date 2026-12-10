package com.remotelink.ui.screens

import android.os.SystemClock
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChange
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.unit.dp
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.remotelink.RL
import com.remotelink.core.jsonOf
import com.remotelink.remote.Viewport
import com.remotelink.remote.ViewportMath
import com.remotelink.remote.ScreenTouchMath
import com.remotelink.ui.components.Gallery
import com.remotelink.ui.components.HudButton
import com.remotelink.ui.components.HudTopBar
import com.remotelink.ui.components.LiveScreenView
import com.remotelink.ui.components.ModeBar
import com.remotelink.ui.components.toast
import com.remotelink.ui.theme.Hud
import kotlinx.coroutines.launch
import kotlin.math.abs
import kotlin.math.max

private const val LONG_PRESS_MS = 450L

/**
 * Direct-touch remote desktop:
 *  tap = left click - two-finger tap = right click - long-press = right click - long-press then drag = drag & drop
 *  one-finger drag = scroll - two-finger pinch/drag = zoom & pan (the laptop crops and re-encodes, so text stays sharp;
 *  the phone previews the change instantly). "Fit screen" always shows the complete laptop screen with its aspect ratio;
 *  "Full screen" hides every bar to use the whole display. Zoom is clamped so all four edges stay reachable.
 */
@Composable
fun RemoteScreenScreen(onBack: () -> Unit, onMode: (String) -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val stats by RL.video.stats.collectAsStateWithLifecycle()
    val mons by RL.video.monitors.collectAsStateWithLifecycle()
    val mon by RL.video.monitor.collectAsStateWithLifecycle()
    val vp by RL.video.viewport.collectAsStateWithLifecycle()
    val settings by RL.settings.flow.collectAsStateWithLifecycle()

    DisposableEffect(Unit) {
        RL.video.acquire("screen")
        onDispose { RL.video.release("screen"); RL.input.releaseAll() }
    }

    var immersive by remember { mutableStateOf(false) }
    val window = (ctx as? android.app.Activity)?.window
    DisposableEffect(immersive) {
        val controller = window?.let { WindowCompat.getInsetsController(it, it.decorView) }
        if (immersive) {
            controller?.systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            controller?.hide(WindowInsetsCompat.Type.systemBars())
        }
        onDispose { controller?.show(WindowInsetsCompat.Type.systemBars()) }
    }

    Column(Modifier.fillMaxSize().then(if (immersive) Modifier else Modifier.statusBarsPadding())) {
        if (!immersive) HudTopBar("Remote screen", onBack) {
            Text(
                (if (vp.w < 0.999f) "×%.1f · ".format(ViewportMath.zoomLevel(vp)) else "") +
                    "${stats.transport.uppercase()} · ${stats.fps}fps · ${stats.kbps}kb · ${stats.rttMs}ms" + if (stats.loss > 0.01f) " · loss ${(stats.loss * 100).toInt()}%" else "",
                style = MaterialTheme.typography.labelSmall, color = Hud.Dim,
            )
        }
        Box(Modifier.weight(1f).fillMaxWidth()) {
            LiveScreenView(Modifier.fillMaxSize()) { rect -> Box(Modifier.fillMaxSize().then(directTouch(rect))) }
            if (immersive) {
                Row(Modifier.align(Alignment.TopEnd).padding(6.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    HudButton("Fit", { RL.video.setViewport(Viewport()) }, primary = vp.w < 0.999f)
                    HudButton("Exit full screen", { immersive = false })
                }
            }
        }
        if (!immersive) Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(8.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            listOf("auto" to "Auto", "high" to "High", "balanced" to "Balanced", "low_latency" to "Fast", "data_saver" to "Saver").forEach { (id, label) ->
                HudButton(label, { RL.video.setPreset(id) }, primary = settings.preset == id)
            }
            if (mons.size > 1) mons.forEach { m -> HudButton("Display ${m.index}", { RL.video.selectMonitor(m.index) }, primary = mon == m.index) }
            HudButton("Fit screen", { RL.video.setViewport(Viewport()) }, primary = vp.w < 0.999f)
            HudButton("Zoom +", { RL.video.setViewport(ViewportMath.zoomPan(RL.video.viewport.value, 1.6f, 0.5f, 0.5f, 0f, 0f)) })
            HudButton("Zoom −", { RL.video.setViewport(ViewportMath.zoomPan(RL.video.viewport.value, 1f / 1.6f, 0.5f, 0.5f, 0f, 0f)) })
            HudButton("Full screen", { immersive = true })
            HudButton("Screenshot", {
                scope.launch {
                    val r = RL.actions.run("sys.screenshot", jsonOf("monitor" to mon), 25_000)
                    if (r is com.remotelink.remote.Actions.Result.Ok) {
                        val bytes = android.util.Base64.decode(r.data.optString("image"), android.util.Base64.DEFAULT)
                        ctx.toast(if (Gallery.saveJpeg(ctx, bytes)) "Saved to Pictures/RemoteLink" else "Could not save the picture")
                    } else ctx.toast("Screenshot failed")
                }
            })
        }
        if (!immersive) ModeBar("screen", onMode)
    }
}

@Composable
private fun directTouch(rect: Rect): Modifier {
    val haptic = LocalHapticFeedback.current
    val rectState = rememberUpdatedState(rect)
    return Modifier.pointerInput(Unit) {
        awaitEachGesture {
            val input = RL.input
            val video = RL.video
            val settings = RL.settings.value
            val step = 36.dp.toPx()
            val slop = viewConfiguration.touchSlop
            val down = awaitFirstDown(requireUnconsumed = false)
            val startRect = rectState.value
            if (!ScreenTouchMath.inside(down.position.x, down.position.y, startRect.left, startRect.top, startRect.width, startRect.height)) {
                down.consume()
                return@awaitEachGesture
            }
            var gestureViewport = video.viewport.value

            fun toMonitor(p: Offset): Pair<Float, Float> {
                val r = rectState.value
                return ScreenTouchMath.map(p.x, p.y, r.left, r.top, r.width, r.height, gestureViewport)
            }

            fun pointerTo(p: Offset) { val (x, y) = toMonitor(p); input.moveAbs(x, y) }

            fun zoomPan(zoom: Float, center: Offset, pan: Offset) {
                val r = rectState.value
                val ax = ((center.x - r.left) / r.width).coerceIn(0f, 1f)
                val ay = ((center.y - r.top) / r.height).coerceIn(0f, 1f)
                gestureViewport = ViewportMath.zoomPan(gestureViewport, zoom, ax, ay, pan.x / r.width, pan.y / r.height)
                video.setViewport(gestureViewport)
            }

            val t0 = SystemClock.uptimeMillis()
            val downPos = down.position
            var last = downPos
            var maxP = 1
            var moved = false
            var longPress = false
            var dragging = false
            var pinched = false
            var scrollAxis = ScreenTouchMath.AXIS_NONE
            var prevDist = 0f
            var prevCenter = Offset.Zero
            val sign = if (settings.naturalScroll) 1f else -1f

            try {
                while (true) {
                    val remain = if (!longPress && !moved && maxP == 1) LONG_PRESS_MS - (SystemClock.uptimeMillis() - t0) else Long.MAX_VALUE
                    val event = if (remain == Long.MAX_VALUE) awaitPointerEvent() else withTimeoutOrNull(max(1L, remain)) { awaitPointerEvent() }
                    if (event == null) { longPress = true; haptic.performHapticFeedback(HapticFeedbackType.LongPress); continue }
                    val pressed = event.changes.filter { it.pressed }
                    if (pressed.isEmpty()) { event.changes.forEach { it.consume() }; break }
                    maxP = max(maxP, pressed.size)
                    if (pressed.size >= 2) {
                        if (dragging) { input.button("left", false); dragging = false }
                        val a = pressed[0].position
                        val b = pressed[1].position
                        val dist = (a - b).getDistance()
                        val center = (a + b) / 2f
                        if (prevDist > 0f) {
                            val pan = center - prevCenter
                            val distanceChange = abs(dist - prevDist)
                            if (ScreenTouchMath.transformStarted(pan.getDistance(), distanceChange, slop)) {
                                val zoom = dist / prevDist
                                zoomPan(zoom, center, pan)
                                pinched = true
                            }
                        }
                        prevDist = dist
                        prevCenter = center
                    } else {
                        prevDist = 0f
                        if (maxP == 1) {
                            val c = pressed[0]
                            val total = c.position - downPos
                            if (!moved && total.getDistance() > slop) {
                                moved = true
                                if (longPress) { pointerTo(downPos); input.button("left", true); dragging = true }
                            }
                            if (moved) {
                                val d = c.position - last
                                if (dragging) pointerTo(c.position)
                                else {
                                    if (scrollAxis == ScreenTouchMath.AXIS_NONE) scrollAxis = ScreenTouchMath.scrollAxis(total.x, total.y, slop)
                                    when (scrollAxis) {
                                        ScreenTouchMath.AXIS_HORIZONTAL -> input.wheel(-sign * d.x / step * settings.scrollSpeed, 0f)
                                        ScreenTouchMath.AXIS_VERTICAL -> input.wheel(0f, sign * d.y / step * settings.scrollSpeed)
                                    }
                                }
                            }
                        }
                    }
                    last = pressed[0].position
                    event.changes.forEach { it.consume() }
                }
            } finally {
                if (dragging) { input.button("left", false); input.releaseAll() }
            }
            val elapsed = SystemClock.uptimeMillis() - t0
            when {
                maxP == 1 && !moved -> { pointerTo(downPos); input.click(if (longPress) "right" else "left") }
                maxP == 2 && !pinched && elapsed < 400 -> { pointerTo(downPos); input.click("right") }
            }
        }
    }
}
