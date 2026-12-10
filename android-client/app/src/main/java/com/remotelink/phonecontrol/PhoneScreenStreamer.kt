package com.remotelink.phonecontrol

import android.content.Context
import android.graphics.Bitmap
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.Image
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.view.WindowManager
import com.remotelink.core.AppLog
import com.remotelink.session.LinkClient
import com.remotelink.session.LinkException
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/**
 * Streams the phone screen to the laptop as JPEG frames over the encrypted link.
 *  - Smooth path: MediaProjection (needs the user's one-time "screen capture" grant, valid until the app stops).
 *  - Fallback: accessibility screenshots, ~2-3 frames/s, no extra prompt.
 * Frames are dropped (never queued) when the link is slow, so the laptop always sees the newest picture.
 */
class PhoneScreenStreamer(private val ctx: Context, private val link: LinkClient) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val thread = HandlerThread("rl-capture").also { it.start() }
    private val handler = Handler(thread.looper)
    private var projection: MediaProjection? = null
    private var display: VirtualDisplay? = null
    private var reader: ImageReader? = null
    private var poll: Job? = null
    private var seq = 0
    private var lastSent = 0L
    private var reuse: Bitmap? = null

    val projectionActive = MutableStateFlow(false)
    @Volatile var sending = false
        private set
    @Volatile private var minIntervalMs = 100L
    @Volatile private var jpegQuality = 60
    @Volatile private var maxWidth = 540

    fun screenSize(): Pair<Int, Int> {
        val b = ctx.getSystemService(WindowManager::class.java).maximumWindowMetrics.bounds
        return b.width() to b.height()
    }

    // ---- MediaProjection lifecycle (called by ScreenCaptureService) ---------------------------------------
    @Synchronized
    fun attach(mp: MediaProjection) {
        detach()
        projection = mp
        val (w, h) = screenSize()
        val scale = minOf(1f, 720f / minOf(w, h))
        val cw = ((w * scale).toInt() and 1.inv()).coerceAtLeast(2)
        val ch = ((h * scale).toInt() and 1.inv()).coerceAtLeast(2)
        val r = ImageReader.newInstance(cw, ch, PixelFormat.RGBA_8888, 2)
        r.setOnImageAvailableListener({ onImage(it) }, handler)
        reader = r
        display = mp.createVirtualDisplay("RemoteLink", cw, ch, ctx.resources.displayMetrics.densityDpi,
            DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, r.surface, null, handler)
        projectionActive.value = true
        AppLog.i("screen capture active ${cw}x$ch")
    }

    @Synchronized
    fun detach() {
        runCatching { display?.release() }
        runCatching { reader?.close() }
        runCatching { projection?.stop() }
        display = null; reader = null; projection = null
        projectionActive.value = false
    }

    // ---- start / stop from the laptop ---------------------------------------------------------------------------
    /** Returns the source in use: "projection" or "accessibility". */
    fun start(fps: Int, quality: Int): String {
        minIntervalMs = (1000 / fps.coerceIn(1, 30)).toLong()
        jpegQuality = quality.coerceIn(25, 90)
        maxWidth = when { quality >= 80 -> 720; quality >= 55 -> 540; else -> 400 }
        if (!sending) OverlayIndicator.hold(ctx)
        sending = true
        poll?.cancel()
        if (projectionActive.value) return "projection"
        if (RemoteAccessibilityService.instance == null) {
            sending = false
            OverlayIndicator.release()
            throw LinkException("needs_permission", "Grant screen capture on the phone first (Settings > Permissions)")
        }
        poll = scope.launch { pollAccessibility() }
        return "accessibility"
    }

    fun stop() {
        if (sending) OverlayIndicator.release()
        sending = false
        poll?.cancel()
        link.send(com.remotelink.core.jsonOf("t" to "ph.screen.state", "on" to false))
    }

    private suspend fun pollAccessibility() {
        while (scope.isActive && sending && !projectionActive.value) {
            val t0 = SystemClock.elapsedRealtime()
            val svc = RemoteAccessibilityService.instance
            if (svc == null) { stop(); return }
            val bmp = svc.screenshot()
            if (bmp != null && link.queuedBytes() < 600_000) publish(bmp, bmp.width, bmp.height)
            delay(maxOf(380L, minIntervalMs, 340L - (SystemClock.elapsedRealtime() - t0)))
        }
    }

    // ---- frame pipeline ---------------------------------------------------------------------------------------------
    private fun onImage(r: ImageReader) {
        val image: Image = try { r.acquireLatestImage() } catch (e: Exception) { null } ?: return
        try {
            val now = SystemClock.elapsedRealtime()
            if (!sending || now - lastSent < minIntervalMs || link.queuedBytes() > 600_000) return
            val plane = image.planes[0]
            val rowPadding = plane.rowStride - plane.pixelStride * image.width
            val wide = image.width + rowPadding / plane.pixelStride
            var bmp = reuse
            if (bmp == null || bmp.width != wide || bmp.height != image.height) {
                bmp = Bitmap.createBitmap(wide, image.height, Bitmap.Config.ARGB_8888).also { reuse = it }
            }
            bmp.copyPixelsFromBuffer(plane.buffer as ByteBuffer)
            val frame = if (rowPadding == 0) bmp else Bitmap.createBitmap(bmp, 0, 0, image.width, image.height)
            lastSent = now
            publish(frame, image.width, image.height)
        } finally {
            image.close()
        }
    }

    private fun publish(src: Bitmap, w: Int, h: Int) {
        var out = src
        if (w > maxWidth) out = Bitmap.createScaledBitmap(src, maxWidth, (h.toLong() * maxWidth / w).toInt().coerceAtLeast(2), true)
        val baos = ByteArrayOutputStream(48_000)
        out.compress(Bitmap.CompressFormat.JPEG, jpegQuality, baos)
        val jpeg = baos.toByteArray()
        val header = ByteBuffer.allocate(9).put(0x30).putInt(seq++).putShort(out.width.toShort()).putShort(out.height.toShort()).array()
        link.sendBinary(header + jpeg)
        if (out !== src) out.recycle()
    }

    /** One JPEG (base64-able) of the current screen for ph.screenshot, or null. */
    suspend fun screenshotJpeg(quality: Int = 85): Triple<ByteArray, Int, Int>? {
        val bmp = RemoteAccessibilityService.instance?.screenshot() ?: return null
        val baos = ByteArrayOutputStream()
        bmp.compress(Bitmap.CompressFormat.JPEG, quality, baos)
        return Triple(baos.toByteArray(), bmp.width, bmp.height)
    }
}
