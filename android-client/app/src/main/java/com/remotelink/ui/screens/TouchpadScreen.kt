package com.remotelink.ui.screens

import android.os.SystemClock
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChange
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.remotelink.RL
import com.remotelink.remote.Vk
import com.remotelink.ui.components.ButtonShape
import com.remotelink.ui.components.HudTopBar
import com.remotelink.ui.components.LiveScreenView
import com.remotelink.ui.components.ModeBar
import com.remotelink.ui.theme.Hud
import kotlin.math.abs
import kotlin.math.max

private class PadState { var lastTapUp = 0L }

/**
 * Laptop-style touchpad. 1 finger: move - tap: click - tap, then touch-and-drag: drag - 2 fingers: scroll, pinch = zoom
 * (Ctrl+wheel), tap = right click - 3 fingers: tap = middle click, swipe up = Task View, down = Show desktop,
 * left/right = switch virtual desktop.
 */
@Composable
fun TouchpadScreen(onBack: () -> Unit, onMode: (String) -> Unit) {
    val state = remember { PadState() }
    DisposableEffect(Unit) {
        RL.video.acquire("pad")
        onDispose { RL.video.release("pad"); RL.input.releaseAll() }
    }
    Column(Modifier.fillMaxSize().statusBarsPadding()) {
        HudTopBar("Touchpad", onBack)
        LiveScreenView(Modifier.fillMaxWidth().weight(0.36f))
        Box(
            Modifier.fillMaxWidth().weight(0.64f).padding(10.dp).clip(ButtonShape).background(Hud.Panel).border(1.dp, Hud.Line, ButtonShape)
                .then(padGestures(state)),
            contentAlignment = Alignment.Center,
        ) {
            Canvas(Modifier.fillMaxSize()) {
                val step = 48.dp.toPx()
                var x = step
                while (x < size.width) { drawLine(Hud.Line.copy(alpha = 0.45f), Offset(x, 0f), Offset(x, size.height)); x += step }
                var y = step
                while (y < size.height) { drawLine(Hud.Line.copy(alpha = 0.45f), Offset(0f, y), Offset(size.width, y)); y += step }
            }
            Text("MOVE · TAP · 2-FINGER SCROLL · 3-FINGER SWIPE", style = MaterialTheme.typography.labelSmall, color = Hud.Dim)
        }
        Row(Modifier.fillMaxWidth().padding(horizontal = 10.dp).padding(bottom = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            PadButton("Left", "left", Modifier.weight(1f))
            PadButton("Middle", "middle", Modifier.weight(0.5f))
            PadButton("Right", "right", Modifier.weight(1f))
        }
        ModeBar("touchpad", onMode)
    }
}

@Composable
private fun PadButton(label: String, button: String, modifier: Modifier) {
    Box(
        modifier.height(54.dp).clip(ButtonShape).background(Hud.PanelHi).border(1.dp, Hud.Line, ButtonShape).pointerInput(button) {
            detectTapGestures(onPress = {
                RL.input.button(button, true)
                try { awaitRelease() } finally { RL.input.button(button, false) } // held = drag / text selection
            })
        },
        contentAlignment = Alignment.Center,
    ) { Text(label.uppercase(), style = MaterialTheme.typography.labelLarge, color = Hud.Ink) }
}

@Composable
private fun padGestures(state: PadState): Modifier = Modifier.pointerInput(Unit) {
    awaitEachGesture {
        val input = RL.input
        val s = RL.settings.value
        val slop = viewConfiguration.touchSlop
        val scrollStep = 30.dp.toPx()
        val zoomStep = 42.dp.toPx()
        val swipeDist = 90.dp.toPx()
        val sign = if (s.naturalScroll) 1f else -1f

        val down = awaitFirstDown(requireUnconsumed = false)
        val t0 = SystemClock.uptimeMillis()
        val dragCandidate = s.tapToClick && t0 - state.lastTapUp < 300
        var maxP = 1
        var moved = false
        var dragging = false
        var last = down.position
        var lastT = t0
        var prevDist = 0f
        var zoomAcc = 0f
        var threeStart: Offset? = null
        var threeFired = false
        var travel2 = 0f
        var travel3 = 0f

        while (true) {
            val event = awaitPointerEvent()
            val pressed = event.changes.filter { it.pressed }
            if (pressed.isEmpty()) { event.changes.forEach { it.consume() }; break }
            maxP = max(maxP, pressed.size)
            when {
                pressed.size == 1 && maxP == 1 -> {
                    val c = pressed[0]
                    val d = c.position - last
                    val now = c.uptimeMillis
                    if (!moved && (c.position - down.position).getDistance() > slop) {
                        moved = true
                        if (dragCandidate) { input.button("left", true); dragging = true }
                    }
                    if (moved) {
                        val speed = d.getDistance() / (now - lastT).coerceAtLeast(1L) // px per ms
                        val gain = s.padSpeed * (1f + 0.35f * speed.coerceAtMost(4f))
                        input.moveRel(d.x * gain, d.y * gain)
                    }
                    lastT = now
                    last = c.position
                }
                pressed.size == 2 -> {
                    moved = true
                    val a = pressed[0]
                    val b = pressed[1]
                    val avg = (a.positionChange() + b.positionChange()) / 2f
                    val dist = (a.position - b.position).getDistance()
                    travel2 += avg.getDistance()
                    val pinchDominant = prevDist > 0f && abs(dist - prevDist) > avg.getDistance() * 1.5f
                    if (pinchDominant) {
                        zoomAcc += dist - prevDist
                        if (abs(zoomAcc) > zoomStep) {
                            input.key(Vk.CTRL, true); input.wheel(0f, if (zoomAcc > 0) 1f else -1f); input.key(Vk.CTRL, false)
                            zoomAcc = 0f
                        }
                    } else {
                        input.wheel(-sign * avg.x / scrollStep * s.scrollSpeed, sign * avg.y / scrollStep * s.scrollSpeed)
                    }
                    prevDist = dist
                }
                pressed.size >= 3 -> {
                    moved = true
                    val center = pressed.map { it.position }.reduce { acc, p -> acc + p } / pressed.size.toFloat()
                    val start = threeStart ?: center.also { threeStart = it }
                    val d = center - start
                    travel3 = maxOf(travel3, d.getDistance())
                    if (!threeFired && d.getDistance() > swipeDist) {
                        threeFired = true
                        if (abs(d.y) > abs(d.x)) {
                            if (d.y < 0) input.chord(listOf("win"), Vk.TAB) else input.chord(listOf("win"), Vk.D)
                        } else {
                            input.chord(listOf("ctrl", "win"), if (d.x < 0) Vk.LEFT else Vk.RIGHT)
                        }
                    }
                }
            }
            event.changes.forEach { it.consume() }
        }
        val elapsed = SystemClock.uptimeMillis() - t0
        if (dragging) {
            input.button("left", false)
        } else if (s.tapToClick && elapsed < 280 && !(moved && maxP == 1)) {
            when (maxP) {
                1 -> { input.click("left"); state.lastTapUp = SystemClock.uptimeMillis() }
                2 -> if (travel2 < slop * 2f) input.click("right")
                3 -> if (!threeFired && travel3 < slop * 2f) input.click("middle")
            }
        }
    }
}
