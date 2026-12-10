package com.remotelink.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Fill
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.remotelink.RL
import com.remotelink.remote.RtcEngine
import com.remotelink.remote.ViewportMath
import com.remotelink.remote.VideoStatus
import com.remotelink.session.LinkState
import com.remotelink.ui.theme.Hud
import org.webrtc.RendererCommon
import org.webrtc.SurfaceViewRenderer
import org.webrtc.VideoTrack

fun fitRect(w: Float, h: Float, aspect: Float): Rect {
    val cw: Float
    val ch: Float
    if (w / h > aspect) { ch = h; cw = h * aspect } else { cw = w; ch = w / aspect }
    val l = (w - cw) / 2f
    val t = (h - ch) / 2f
    return Rect(l, t, l + cw, t + ch)
}

@Composable
fun RtcSurface(track: VideoTrack, modifier: Modifier = Modifier) {
    var renderer by remember { mutableStateOf<SurfaceViewRenderer?>(null) }
    AndroidView(
        modifier = modifier,
        factory = { ctx ->
            SurfaceViewRenderer(ctx).apply {
                init(RtcEngine.eglBase.eglBaseContext, null)
                setScalingType(RendererCommon.ScalingType.SCALE_ASPECT_FIT)
                setEnableHardwareScaler(true)
                renderer = this
            }
        },
        onRelease = { it.release() },
    )
    DisposableEffect(track, renderer) {
        val r = renderer
        if (r != null) track.addSink(r)
        onDispose { if (r != null) runCatching { track.removeSink(r) } }
    }
}

/**
 * The live laptop screen (WebRTC video or JPEG frames), the laptop's mouse cursor drawn locally, and a slot for the
 * touch layer. The slot receives the rectangle where the picture really is (letterboxing excluded).
 */
@Composable
fun LiveScreenView(modifier: Modifier = Modifier, showCursor: Boolean = true, overlay: @Composable BoxScope.(Rect) -> Unit = {}) {
    val video = RL.video
    val status by video.status.collectAsStateWithLifecycle()
    val transport by video.transport.collectAsStateWithLifecycle()
    val track by video.track.collectAsStateWithLifecycle()
    val frame by video.frame.collectAsStateWithLifecycle()
    val mons by video.monitors.collectAsStateWithLifecycle()
    val mon by video.monitor.collectAsStateWithLifecycle()
    val vp by video.viewport.collectAsStateWithLifecycle()
    val cursor by video.cursor.collectAsStateWithLifecycle()
    val link by RL.link.state.collectAsStateWithLifecycle()
    val ui by RL.link.uiState.collectAsStateWithLifecycle()
    val frameVp by video.frameViewport.collectAsStateWithLifecycle()

    BoxWithConstraints(modifier.background(Color.Black)) {
        val w = constraints.maxWidth.toFloat()
        val h = constraints.maxHeight.toFloat()
        val m = mons.firstOrNull { it.index == mon }
        val aspect = if (m != null) (m.width * vp.w) / (m.height * vp.h) else 16f / 9f
        val rect = fitRect(w, h, aspect)

        val t = track
        val f = frame
        // Instant preview: while the laptop re-crops (zoom/pan) the picture on screen is scaled/shifted locally to the
        // viewport the user asked for, so gestures feel immediate. The picture rectangle has the same aspect for every
        // viewport (zoom is isotropic), so one transform about the rectangle's top-left corner is exact.
        val pv = ViewportMath.preview(frameVp, vp)
        Box(Modifier.fillMaxSize().clipToBounds()) {
            Box(
                Modifier.fillMaxSize().graphicsLayer {
                    transformOrigin = TransformOrigin(rect.left / w, rect.top / h)
                    scaleX = pv[0]; scaleY = pv[1]
                    translationX = pv[2] * rect.width; translationY = pv[3] * rect.height
                },
            ) {
                if (transport == "webrtc" && t != null) RtcSurface(t, Modifier.fillMaxSize())
                else if (f != null) Image(bitmap = f, contentDescription = "Laptop screen", contentScale = ContentScale.Fit, modifier = Modifier.fillMaxSize())
            }
        }

        val cur = cursor
        if (showCursor && cur != null && cur.visible && status == VideoStatus.Live) {
            Canvas(Modifier.fillMaxSize()) {
                val u = (cur.x - vp.x) / vp.w
                val v = (cur.y - vp.y) / vp.h
                if (u in 0f..1f && v in 0f..1f) {
                    val p = Offset(rect.left + u * rect.width, rect.top + v * rect.height)
                    val monitor = mons.firstOrNull { it.index == mon }
                    val cursorImage = cur.image
                    if (cursorImage != null && monitor != null) {
                        // The cursor is a native Windows bitmap. Scale from monitor pixels through the active crop,
                        // and place the image so its native hotspot remains on the remote pointer coordinate.
                        val sx = rect.width / (monitor.width * vp.w)
                        val sy = rect.height / (monitor.height * vp.h)
                        drawImage(
                            image = cursorImage,
                            dstOffset = IntOffset((p.x - cur.hotspotX * sx).toInt(), (p.y - cur.hotspotY * sy).toInt()),
                            dstSize = IntSize((cursorImage.width * sx).toInt().coerceAtLeast(1), (cursorImage.height * sy).toInt().coerceAtLeast(1)),
                        )
                    } else {
                        val s = density * 1.25f
                        val path = Path().apply {
                            moveTo(p.x, p.y); lineTo(p.x, p.y + 15 * s); lineTo(p.x + 4 * s, p.y + 11.5f * s); lineTo(p.x + 7 * s, p.y + 18 * s)
                            lineTo(p.x + 9.5f * s, p.y + 17 * s); lineTo(p.x + 6.5f * s, p.y + 10.5f * s); lineTo(p.x + 11.5f * s, p.y + 10.5f * s); close()
                        }
                        drawPath(path, Hud.Cyan, style = Fill)
                        drawPath(path, Color.Black, style = Stroke(width = 1.2f * density))
                    }
                }
            }
        }

        overlay(rect)

        if (status != VideoStatus.Live) {
            val (title, detail) = when {
                !ui.controllable -> ui.title.uppercase() to ui.detail  // locked / sleeping / waking / offline ... says exactly that
                status is VideoStatus.Failed -> "NO PICTURE" to (status as VideoStatus.Failed).message
                else -> "CONNECTING TO SCREEN" to "Negotiating low-latency video…"
            }
            Column(Modifier.align(Alignment.Center).padding(24.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Text(title, style = MaterialTheme.typography.titleMedium, color = Hud.Amber)
                Text(detail, style = MaterialTheme.typography.bodySmall, color = Hud.Dim, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 4.dp))
                if (!ui.controllable) HostStateActions(ui, Modifier.padding(top = 12.dp))
                else if (status is VideoStatus.Failed) HudButton("Retry", { video.retry() }, Modifier.padding(top = 12.dp), primary = true)
            }
        }
    }
}
