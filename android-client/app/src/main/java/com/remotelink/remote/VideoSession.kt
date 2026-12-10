package com.remotelink.remote

import android.content.Context
import android.graphics.BitmapFactory
import android.util.Base64
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import com.remotelink.core.AppLog
import com.remotelink.core.dbl
import com.remotelink.core.bool
import com.remotelink.core.int
import com.remotelink.core.jsonOf
import com.remotelink.core.objects
import com.remotelink.core.str
import com.remotelink.session.LinkClient
import com.remotelink.session.LinkException
import com.remotelink.session.LinkState
import com.remotelink.session.Monitor
import com.remotelink.settings.SettingsStore
import java.util.concurrent.atomic.AtomicInteger
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONObject
import org.webrtc.DefaultVideoDecoderFactory
import org.webrtc.DefaultVideoEncoderFactory
import org.webrtc.EglBase
import org.webrtc.IceCandidate
import org.webrtc.DataChannel
import org.webrtc.MediaConstraints
import org.webrtc.MediaStream
import org.webrtc.PeerConnection
import org.webrtc.PeerConnectionFactory
import org.webrtc.RtpReceiver
import org.webrtc.RtpTransceiver
import org.webrtc.SdpObserver
import org.webrtc.SessionDescription
import org.webrtc.VideoSink
import org.webrtc.VideoTrack
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

private const val SETTLE_MS = 280L

data class RemoteCursor(
    val x: Float,
    val y: Float,
    val shape: String,
    val visible: Boolean,
    val image: ImageBitmap? = null,
    val hotspotX: Int = 0,
    val hotspotY: Int = 0,
)
data class VideoStats(val transport: String = "", val fps: Int = 0, val kbps: Int = 0, val rttMs: Int = 0, val loss: Float = 0f, val level: Int = 0, val captureError: String? = null)

sealed interface VideoStatus {
    data object Idle : VideoStatus
    data object Starting : VideoStatus
    data object Live : VideoStatus
    data class Failed(val message: String) : VideoStatus
}

object RtcEngine {
    val eglBase: EglBase by lazy { EglBase.create() }
    @Volatile private var factory: PeerConnectionFactory? = null

    @Synchronized
    fun factory(ctx: Context): PeerConnectionFactory = factory ?: run {
        PeerConnectionFactory.initialize(PeerConnectionFactory.InitializationOptions.builder(ctx.applicationContext).createInitializationOptions())
        PeerConnectionFactory.builder()
            .setVideoDecoderFactory(DefaultVideoDecoderFactory(eglBase.eglBaseContext))
            .setVideoEncoderFactory(DefaultVideoEncoderFactory(eglBase.eglBaseContext, true, true))
            .createPeerConnectionFactory().also { factory = it }
    }
}

/** Receives the laptop's WebRTC screen video: sets the offer, produces the answer (all ICE candidates included). */
class RtcReceiver(
    private val ctx: Context,
    private val iceServers: List<String>,
    private val onTrack: (VideoTrack) -> Unit,
    private val onState: (PeerConnection.PeerConnectionState?) -> Unit,
) {
    private var pc: PeerConnection? = null
    private var track: VideoTrack? = null
    val frames = AtomicInteger(0)
    private val counter = VideoSink { frames.incrementAndGet() }

    suspend fun answer(offerSdp: String): String {
        val servers = iceServers.map { PeerConnection.IceServer.builder(it).createIceServer() }
        val cfg = PeerConnection.RTCConfiguration(servers).apply { sdpSemantics = PeerConnection.SdpSemantics.UNIFIED_PLAN }
        val gathered = CompletableDeferred<Unit>()
        val observer = object : PeerConnection.Observer {
            override fun onSignalingChange(s: PeerConnection.SignalingState?) {}
            override fun onIceConnectionChange(s: PeerConnection.IceConnectionState?) {}
            override fun onIceConnectionReceivingChange(b: Boolean) {}
            override fun onIceGatheringChange(s: PeerConnection.IceGatheringState?) { if (s == PeerConnection.IceGatheringState.COMPLETE) gathered.complete(Unit) }
            override fun onIceCandidate(c: IceCandidate?) {}
            override fun onIceCandidatesRemoved(c: Array<out IceCandidate>?) {}
            override fun onAddStream(s: MediaStream?) {}
            override fun onRemoveStream(s: MediaStream?) {}
            override fun onDataChannel(d: DataChannel?) {}
            override fun onRenegotiationNeeded() {}
            override fun onAddTrack(r: RtpReceiver?, streams: Array<out MediaStream>?) {}
            override fun onTrack(t: RtpTransceiver?) { (t?.receiver?.track() as? VideoTrack)?.let { attach(it) } }
            override fun onConnectionChange(s: PeerConnection.PeerConnectionState?) { onState(s) }
        }
        val conn = RtcEngine.factory(ctx).createPeerConnection(cfg, observer) ?: throw IllegalStateException("PeerConnection could not be created")
        pc = conn
        conn.setRemote(SessionDescription(SessionDescription.Type.OFFER, offerSdp))
        val answer = conn.createAnswerSuspend()
        conn.setLocal(answer)
        withTimeoutOrNull(3_500) { gathered.await() }
        return conn.localDescription.description
    }

    private fun attach(t: VideoTrack) {
        track = t
        t.setEnabled(true)
        t.addSink(counter)
        onTrack(t)
    }

    fun close() {
        runCatching { track?.removeSink(counter) }
        runCatching { pc?.close() }
        runCatching { pc?.dispose() }
        pc = null
        track = null
    }

    private suspend fun PeerConnection.setRemote(d: SessionDescription) = suspendCancellableCoroutine<Unit> { c ->
        setRemoteDescription(object : SdpObserver {
            override fun onCreateSuccess(s: SessionDescription?) {}
            override fun onSetSuccess() { c.resume(Unit) }
            override fun onCreateFailure(e: String?) {}
            override fun onSetFailure(e: String?) { c.resumeWithException(IllegalStateException("setRemoteDescription: $e")) }
        }, d)
    }

    private suspend fun PeerConnection.setLocal(d: SessionDescription) = suspendCancellableCoroutine<Unit> { c ->
        setLocalDescription(object : SdpObserver {
            override fun onCreateSuccess(s: SessionDescription?) {}
            override fun onSetSuccess() { c.resume(Unit) }
            override fun onCreateFailure(e: String?) {}
            override fun onSetFailure(e: String?) { c.resumeWithException(IllegalStateException("setLocalDescription: $e")) }
        }, d)
    }

    private suspend fun PeerConnection.createAnswerSuspend(): SessionDescription = suspendCancellableCoroutine { c ->
        createAnswer(object : SdpObserver {
            override fun onCreateSuccess(s: SessionDescription?) { if (s != null) c.resume(s) else c.resumeWithException(IllegalStateException("empty answer")) }
            override fun onSetSuccess() {}
            override fun onCreateFailure(e: String?) { c.resumeWithException(IllegalStateException("createAnswer: $e")) }
            override fun onSetFailure(e: String?) {}
        }, MediaConstraints())
    }
}

/**
 * The live laptop screen. Reference-counted: every screen that shows video calls acquire()/release(); the stream
 * runs while at least one is visible. Transport is WebRTC (low latency) with automatic fallback to JPEG-over-WSS.
 */
class VideoSession(private val ctx: Context, private val link: LinkClient, private val settings: SettingsStore) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val mutex = Mutex()
    private val owners = LinkedHashSet<Any>()
    private var stopJob: Job? = null
    private var viewportJob: Job? = null
    private var watchdog: Job? = null
    private var rtc: RtcReceiver? = null

    val status = MutableStateFlow<VideoStatus>(VideoStatus.Idle)
    val stats = MutableStateFlow(VideoStats())
    val transport = MutableStateFlow("")
    val monitors = MutableStateFlow<List<Monitor>>(emptyList())
    val monitor = MutableStateFlow(1)
    /** What the user wants to see (updated instantly by gestures). Touch coordinates are always mapped with this. */
    val viewport = MutableStateFlow(Viewport())
    /** What the picture currently on screen actually shows; differs from [viewport] only while the laptop catches up (the UI previews the difference locally). */
    val frameViewport = MutableStateFlow(Viewport())
    @Volatile private var acked = Viewport()
    val cursor = MutableStateFlow<RemoteCursor?>(null)
    val frame = MutableStateFlow<ImageBitmap?>(null)
    val track = MutableStateFlow<VideoTrack?>(null)
    @Volatile var active = false
        private set

    init {
        scope.launch { link.events.collect { onEvent(it) } }
        scope.launch { link.binary.collect { onBinary(it) } }
        scope.launch {
            link.ready.collect { ready -> // never "Online" just because a network path exists: locked / sleeping laptops have no screen to stream
                if (ready) { if (owners.isNotEmpty()) startStream() }
                else { teardownLocal(); if (status.value != VideoStatus.Idle) status.value = VideoStatus.Starting }
            }
        }
    }

    fun acquire(owner: Any) {
        synchronized(owners) { owners.add(owner); active = true }
        stopJob?.cancel()
        if (status.value is VideoStatus.Idle || status.value is VideoStatus.Failed) scope.launch { startStream() }
    }

    fun release(owner: Any) {
        val empty = synchronized(owners) { owners.remove(owner); active = owners.isNotEmpty(); owners.isEmpty() }
        if (empty) {
            stopJob?.cancel()
            stopJob = scope.launch { delay(4_000); if (owners.isEmpty()) stopStream() } // survives quick screen switches
        }
    }

    fun retry() { scope.launch { startStream() } }

    private suspend fun startStream() = mutex.withLock {
        if (!link.ready.value) return@withLock
        status.value = VideoStatus.Starting
        teardownLocal()
        val s = settings.value
        val vp = viewport.value
        acked = vp
        frameViewport.value = vp // a fresh stream starts already cropped to the requested viewport
        val req = jsonOf("mode" to s.videoMode, "preset" to s.preset, "max_fps" to s.maxFps, "monitor" to monitor.value,
            "viewport" to listOf(vp.x, vp.y, vp.w, vp.h))
        try {
            val res = link.request("screen.start", req, 25_000)
            monitors.value = res.optJSONArray("monitors")?.objects()?.map { Monitor(it.int("index", 1), it.int("left"), it.int("top"), it.int("width", 1920), it.int("height", 1080)) } ?: emptyList()
            monitor.value = res.int("monitor", 1)
            transport.value = res.str("transport")
            if (transport.value == "webrtc") beginWebRtc(res.str("offer")) else AppLog.i("screen: WSS transport")
        } catch (e: LinkException) {
            AppLog.w("screen.start failed: ${e.code}")
            status.value = VideoStatus.Failed(e.message ?: e.code)
        }
    }

    private fun beginWebRtc(offer: String) {
        val ice = link.host.value?.iceServers ?: emptyList()
        lateinit var r: RtcReceiver
        r = RtcReceiver(ctx, ice,
            onTrack = { t ->
                track.value = t
                status.value = VideoStatus.Live
                watchdog?.cancel()
                watchdog = scope.launch { // connected but nothing decodes (codec/driver problem): switch to the WSS transport
                    delay(9_000)
                    if (r.frames.get() == 0 && transport.value == "webrtc") link.send(jsonOf("t" to "screen.fallback", "reason" to "no_frames"))
                }
            },
            onState = { st ->
                AppLog.d("webrtc state: $st")
                if (st == PeerConnection.PeerConnectionState.FAILED) link.send(jsonOf("t" to "screen.fallback", "reason" to "phone_ice_failed"))
            })
        rtc = r
        scope.launch {
            try {
                link.send(jsonOf("t" to "rtc.answer", "sdp" to r.answer(offer)))
            } catch (e: Exception) {
                AppLog.w("webrtc answer failed", e)
                link.send(jsonOf("t" to "screen.fallback", "reason" to "answer_failed"))
            }
        }
    }

    private fun teardownLocal() {
        watchdog?.cancel()
        val r = rtc
        rtc = null
        track.value = null
        frame.value = null
        if (r != null) scope.launch { delay(200); r.close() } // let the renderer release its sink first
    }

    private fun stopStream() {
        link.send(jsonOf("t" to "screen.stop"))
        teardownLocal()
        status.value = VideoStatus.Idle
        transport.value = ""
    }

    private fun onEvent(m: JSONObject) {
        when (m.str("t")) {
            "screen.transport" -> if (m.str("transport") == "ws") {
                AppLog.i("laptop switched screen to WSS (${m.str("reason")})")
                teardownLocal()
                transport.value = "ws"
                status.value = VideoStatus.Starting
            }
            "screen.stats" -> stats.value = VideoStats(m.str("transport"), m.int("fps"), m.int("kbps"), m.int("rtt"), m.dbl("loss").toFloat(), m.int("level"), m.str("capture_error").ifBlank { null })
            "cursor" -> {
                val old = cursor.value
                val imageData = m.optJSONObject("image")
                val cursorImage = imageData?.optString("png")?.takeIf { it.isNotBlank() }?.let { encoded ->
                    runCatching {
                        val bytes = Base64.decode(encoded, Base64.DEFAULT)
                        BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()
                    }.getOrNull()
                } ?: old?.image
                cursor.value = RemoteCursor(
                    x = m.dbl("x").toFloat(),
                    y = m.dbl("y").toFloat(),
                    shape = m.str("s", "arrow"),
                    visible = m.bool("v", true),
                    image = cursorImage,
                    hotspotX = imageData?.optInt("hx") ?: old?.hotspotX ?: 0,
                    hotspotY = imageData?.optInt("hy") ?: old?.hotspotY ?: 0,
                )
            }
            "screen.error" -> status.value = VideoStatus.Failed(m.str("reason", "screen error"))
        }
    }

    private fun onBinary(p: ByteArray) {
        if (p.size < 12 || p[0] != 0x10.toByte() || owners.isEmpty()) return
        val bmp = BitmapFactory.decodeByteArray(p, 9, p.size - 9) ?: return
        frame.value = bmp.asImageBitmap()
        if (status.value != VideoStatus.Live) status.value = VideoStatus.Live
    }

    // ---- live changes -----------------------------------------------------------------------------------
    /**
     * Gestures call this at touch rate. The target viewport changes instantly (the UI previews it by scaling the frame that
     * is on screen); a single sender keeps asking the laptop for the LATEST target until it has been applied - an update that
     * arrives while a request is in flight is never dropped - and then lets the preview settle onto the new frames.
     */
    fun setViewport(v: Viewport) {
        viewport.value = v.clamped()
        if (viewportJob?.isActive == true) return
        viewportJob = scope.launch {
            var failures = 0
            while (true) {
                delay(50)
                val c = viewport.value
                if (c == acked) break
                val ok = runCatching { link.request("screen.config", jsonOf("viewport" to listOf(c.x, c.y, c.w, c.h)), 4_000) }.isSuccess
                if (ok) {
                    failures = 0
                    acked = c
                    delay(SETTLE_MS) // encoder + network latency until frames cropped to [c] are what is on screen
                    if (viewport.value == c) frameViewport.value = c
                } else if (!link.ready.value || ++failures >= 5) break else delay(300)
            }
            if (viewport.value != acked) frameViewport.value = acked // gave up: do not leave a preview that the laptop never matched
        }
    }

    fun selectMonitor(index: Int) {
        monitor.value = index
        viewport.value = Viewport()
        frameViewport.value = Viewport()
        acked = Viewport()
        scope.launch { runCatching { link.request("screen.config", jsonOf("monitor" to index, "viewport" to listOf(0f, 0f, 1f, 1f)), 4_000) } }
    }

    fun setPreset(preset: String) {
        settings.update { it.copy(preset = preset) }
        scope.launch { runCatching { link.request("screen.config", jsonOf("preset" to preset), 4_000) } }
    }
}
