package com.remotelink.session

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.os.Build
import android.os.SystemClock
import com.remotelink.core.AppLog
import com.remotelink.core.bool
import com.remotelink.core.dbl
import com.remotelink.core.int
import com.remotelink.core.jsonOf
import com.remotelink.core.obj
import com.remotelink.core.objects
import com.remotelink.core.str
import com.remotelink.core.strings
import com.remotelink.security.ChannelException
import com.remotelink.security.SecureStore
import com.remotelink.security.Wire
import com.remotelink.settings.SettingsStore
import com.remotelink.wake.WakeOnLan
import java.io.IOException
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.TimeoutCancellationException
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.joinAll
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeout
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONObject

sealed interface LinkState {
    data object Idle : LinkState
    data class Connecting(val attempt: Int) : LinkState
    /** First pairing: the user must compare this fingerprint with the one in the laptop's RemoteLink window. */
    data class NeedsTrust(val fingerprint: String) : LinkState
    data class Online(val path: String) : LinkState
    data class Offline(val reason: String, val retryInSec: Int) : LinkState
    /** Needs the user (wrong password, session revoked, different laptop ...). The loop stops until they act. */
    data class AuthFailed(val reason: String, val message: String) : LinkState
}

class LinkException(val code: String, message: String) : Exception(message)

data class Monitor(val index: Int, val left: Int, val top: Int, val width: Int, val height: Int)
data class LanAddr(val ip: String, val broadcast: String, val mac: String)
data class HostInfo(
    val name: String, val os: String, val user: String, val version: String, val fingerprint: String,
    val monitors: List<Monitor>, val macs: List<String>, val lan: List<LanAddr>, val wolPort: Int,
    val iceServers: List<String>, val perms: Map<String, Boolean>, val paused: Boolean, val webrtc: Boolean,
) {
    companion object {
        fun from(o: JSONObject) = HostInfo(
            name = o.str("name", "Laptop"), os = o.str("os"), user = o.str("user"), version = o.str("version"),
            fingerprint = o.str("fingerprint"),
            monitors = o.optJSONArray("monitors")?.objects()?.map { Monitor(it.int("index", 1), it.int("left"), it.int("top"), it.int("width", 1920), it.int("height", 1080)) } ?: emptyList(),
            macs = o.optJSONArray("macs")?.strings() ?: emptyList(),
            lan = o.optJSONArray("lan")?.objects()?.map { LanAddr(it.str("ip"), it.str("broadcast", "255.255.255.255"), it.str("mac")) } ?: emptyList(),
            wolPort = o.int("wol_port", 9),
            iceServers = o.optJSONArray("ice_servers")?.strings() ?: emptyList(),
            perms = o.obj("perms")?.let { p -> p.keys().asSequence().associateWith { p.optBoolean(it) } } ?: emptyMap(),
            paused = o.bool("paused"), webrtc = o.obj("caps")?.bool("webrtc") ?: false,
        )
    }
}

data class HostStatus(val cpu: Double, val mem: Double, val battery: Int?, val plugged: Boolean, val uptimeSec: Long, val window: String)

fun interface PhoneRequestHandler {
    /** Handles a laptop -> phone request ("ph.*"). Throw LinkException(code, message) to report a refusal. */
    suspend fun handle(type: String, msg: JSONObject): JSONObject
}

/**
 * Owns the connection to the laptop: tries LAN / internet / tunnel paths in parallel, pins and verifies the
 * laptop's identity, authenticates (rotating refresh token), keeps the link alive and reconnects forever with
 * back-off - also immediately when the phone's network changes.
 */
class LinkClient(private val app: Context, private val settings: SettingsStore, private val secure: SecureStore) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val cm = app.getSystemService(ConnectivityManager::class.java)
    private val resolver = EndpointResolver()

    val state = MutableStateFlow<LinkState>(LinkState.Idle)
    val host = MutableStateFlow<HostInfo?>(null)
    val hostStatus = MutableStateFlow<HostStatus?>(null)
    val rttMs = MutableStateFlow<Int?>(null)
    /** What the laptop says about itself over the open session (locked, unlocking, sleeping ...). Null = not connected. */
    val hostPhase = MutableStateFlow<HostPhase?>(null)
    /** The single source of truth for the UI: Connecting / Online / Offline / Locked / Unlocking / Unlock failed / Sleeping / Waking / Powered off / Reconnecting. */
    val uiState = MutableStateFlow(HostUiState(HostUi.CONNECTING, "Connecting"))
    val diagnostics = MutableStateFlow(ConnectionDiagnostics("checking", "checking", "not checked", "not signed in", 0, null))
    /** True only when the Windows desktop can be controlled right now (never merely because a network path exists). */
    val ready = MutableStateFlow(false)
    val events = MutableSharedFlow<JSONObject>(extraBufferCapacity = 128, onBufferOverflow = BufferOverflow.DROP_OLDEST)
    val binary = MutableSharedFlow<ByteArray>(extraBufferCapacity = 4, onBufferOverflow = BufferOverflow.DROP_OLDEST)
    @Volatile var phoneHandler: PhoneRequestHandler? = null
    @Volatile var fastPing: () -> Boolean = { false }
    @Volatile var onOnline: suspend () -> Unit = {}

    private var runJob: Job? = null
    @Volatile private var active: Link? = null
    @Volatile private var pendingLogin: Pair<String, String>? = null
    @Volatile private var trustDecision: CompletableDeferred<Boolean>? = null
    @Volatile private var authWaiter: CompletableDeferred<JSONObject>? = null
    @Volatile private var closedSignal: CompletableDeferred<Unit>? = null
    @Volatile private var lastRx = 0L
    @Volatile private var endpoint: Endpoint? = null
    private val resolving = AtomicBoolean(false)
    @Volatile private var lastAnnounced: String? = null
    @Volatile private var wakeSentAt: Long? = null
    @Volatile private var failedAttempts = 0
    @Volatile private var everConnected = settings.value.laptopName.isNotBlank()
    private val pending = ConcurrentHashMap<Int, CompletableDeferred<JSONObject>>()
    private val nextId = AtomicInteger(1)
    private val wake = Channel<Unit>(Channel.CONFLATED)
    private var netCallbackRegistered = false
    private var defaultNet: Network? = null

    init {
        endpoint = settings.value.let { if (it.endpointHost.isNotBlank()) Endpoint(it.endpointHost, it.endpointIssued, it.endpointTtl) else null }
        scope.launch { state.collect { recomputeUi() } }
        scope.launch { hostPhase.collect { recomputeUi() } }
        scope.launch { while (true) { delay(1_000); recomputeUi() } } // rolls the 2-minute wake window over by itself
    }

    val isOnline: Boolean get() = state.value is LinkState.Online

    private fun phoneHasInternet(): Boolean {
        val caps = cm.getNetworkCapabilities(cm.activeNetwork) ?: return false
        return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
    }

    private fun recomputeUi() {
        val st = state.value
        val ui = HostUiLogic.derive(LinkFacts(
            connected = st is LinkState.Online, connecting = st is LinkState.Connecting, everConnected = everConnected,
            failedAttempts = failedAttempts, phoneHasInternet = phoneHasInternet(), phase = hostPhase.value,
            lastAnnounced = lastAnnounced, wakeSentAtMs = wakeSentAt, nowMs = System.currentTimeMillis(),
            canWake = settings.value.wakeMacs.isNotEmpty(),
        ))
        uiState.value = ui
        ready.value = ui.controllable && st is LinkState.Online
        val internet = phoneHasInternet()
        val retry = (st as? LinkState.Offline)?.retryInSec
        diagnostics.value = ConnectionDiagnostics(
            phoneInternet = if (internet) "internet available" else "no validated internet",
            addressDiscovery = when { resolving.get() -> "looking up laptop address"; endpoint != null -> "cached signed address available"; internet -> "no cached address"; else -> "waiting for network" },
            laptopReachability = when (st) { is LinkState.Online -> "reachable via ${st.path}"; is LinkState.Connecting -> "trying saved addresses"; is LinkState.Offline -> "no response yet (power state unknown)"; else -> "not connected" },
            signIn = when (st) { is LinkState.Online -> "signed in"; is LinkState.NeedsTrust -> "confirm laptop identity"; is LinkState.AuthFailed -> "needs attention: ${st.reason}"; else -> if (settings.value.username.isBlank()) "credentials not entered" else "waiting for laptop" },
            failedAttempts = failedAttempts, retryInSeconds = retry,
        )
    }

    private fun phaseFrom(o: JSONObject) = HostPhase(
        state = o.str("state", "ready"), detail = o.str("detail"), canControl = o.bool("can_control", true),
        canUnlock = o.bool("can_unlock"), unlockConfigured = o.bool("unlock_configured", true),
    )

    private fun applyPhase(p: HostPhase?) {
        hostPhase.value = p
        lastAnnounced = p?.state?.takeIf { it == "sleeping" || it == "shutting_down" || it == "restarting" }
        if (p?.state !in setOf("sleeping", "shutting_down", "restarting")) wakeSentAt = null // any live, non-announcing session means the wake worked
        recomputeUi()
    }

    /** Ask Windows to unlock through its own sign-in (credential provider). Throws LinkException with a readable message. */
    suspend fun unlockLaptop(): JSONObject = request("unlock.request", jsonOf("confirm" to true), 15_000)

    /** Sends Wake-on-LAN and keeps reconnecting for two minutes; the UI shows "Waking laptop" until it is back or the window ends. */
    suspend fun wakeLaptop(): WakeOnLan.Result {
        val r = WakeOnLan.send(app, settings.value)
        if (r.packets > 0) {
            wakeSentAt = System.currentTimeMillis()
            recomputeUi()
            scope.launch {
                repeat(30) { delay(4_000); if (isOnline) return@launch; kick() }
            }
        }
        return r
    }

    private fun endpointUrl(): String? {
        val e = endpoint ?: return null
        // Before pairing, reject an expired record. After pairing, it is only an address hint;
        // the pinned end-to-end TLS identity still decides whether the peer is the laptop.
        return if (secure.pinnedSpki != null || System.currentTimeMillis() / 1000 <= e.expires + EndpointRecord.SKEW_SECONDS) e.url() else null
    }

    /** Looks up the newest signed endpoint on every channel without blocking the connection attempt; kicks a retry when it changed. */
    private fun refreshEndpoint(s: com.remotelink.settings.AppSettings, pinned: ByteArray?) {
        if (s.tunnelUrl.isNotBlank()) return // developer/debug override in use
        if (s.duckdns.isBlank() && pinned == null) return
        if (!resolving.compareAndSet(false, true)) return
        scope.launch {
            try {
                val found = resolver.resolve(s.duckdns, pinned, endpoint?.issued ?: 0L) ?: return@launch
                val changed = found.host != endpoint?.host
                endpoint = found
                settings.update { it.copy(endpointHost = found.host, endpointIssued = found.issued, endpointTtl = found.ttl) }
                if (changed) { AppLog.i("new laptop endpoint discovered automatically"); if (!isOnline) kick() }
            } finally { resolving.set(false) }
        }
    }

    // ---------------------------------------------------------------------------------------------- API
    fun hasCredentials(): Boolean = secure.refreshToken != null

    fun start() {
        registerNetworkCallback()
        if (runJob?.isActive == true) return
        runJob = scope.launch { runLoop() }
    }

    fun stop() {
        runJob?.cancel()
        runJob = null
        active?.close(1000, "stopped")
        active = null
        state.value = LinkState.Idle
    }

    /** Wakes the retry timer (network came back, user tapped Connect ...). */
    fun kick() { wake.trySend(Unit) }

    fun signIn(hostInput: String, port: Int, tunnelUrl: String, username: String, password: String) {
        stop()
        val h = Profiles.hostOnly(hostInput)
        val sub = if (h.endsWith(".duckdns.org")) h.removeSuffix(".duckdns.org") else ""
        settings.update { it.copy(host = h, port = port, duckdns = sub, tunnelUrl = tunnelUrl.trim(), username = username.trim()) }
        pendingLogin = username.trim() to password
        start()
    }

    fun confirmTrust(accept: Boolean) { trustDecision?.complete(accept) }

    fun signOut() {
        stop()
        pendingLogin = null
        secure.clearSession()
        host.value = null
        hostPhase.value = null
        lastAnnounced = null
        wakeSentAt = null
    }

    /** Forget the pinned laptop identity too (use when you set up a different laptop / reinstalled the agent). */
    fun forgetLaptop() {
        signOut()
        secure.pinnedSpki = null
    }

    suspend fun request(type: String, data: JSONObject? = null, timeoutMs: Long = 10_000): JSONObject {
        val link = active ?: throw LinkException("offline", "The laptop is offline")
        val id = nextId.getAndIncrement()
        val waiter = CompletableDeferred<JSONObject>()
        pending[id] = waiter
        val msg = JSONObject(data?.toString() ?: "{}").put("t", type).put("id", id)
        try {
            if (!link.sendJson(msg)) throw LinkException("offline", "The laptop is offline")
            val res = try { withTimeout(timeoutMs) { waiter.await() } } catch (e: TimeoutCancellationException) {
                throw LinkException("timeout", "The laptop did not answer in time")
            }
            if (!res.bool("ok")) throw LinkException(res.str("err", "failed"), res.str("msg").ifBlank { res.str("err", "failed") })
            when (type) { // the laptop is about to go away: say why instead of just "offline"
                "sys.sleep", "sys.hibernate" -> { lastAnnounced = "sleeping"; recomputeUi() }
                "sys.restart" -> { lastAnnounced = "restarting"; recomputeUi() }
                "sys.shutdown" -> { lastAnnounced = "shutting_down"; recomputeUi() }
                "sys.power.cancel" -> { lastAnnounced = null; recomputeUi() }
            }
            return res.obj("data") ?: JSONObject()
        } finally {
            pending.remove(id)
        }
    }

    /** Fire-and-forget (mouse/keyboard events, signalling). */
    fun send(msg: JSONObject): Boolean = active?.sendJson(msg) ?: false
    fun sendBinary(payload: ByteArray): Boolean = active?.sendBinary(payload) ?: false
    fun queuedBytes(): Long = active?.queuedBytes() ?: 0L

    // --------------------------------------------------------------------------------------- connect loop
    private sealed interface Outcome {
        data object Closed : Outcome
        data object AuthRejected : Outcome
        data class Failed(val reason: String, val waitMs: Long? = null) : Outcome
    }

    private suspend fun runLoop() {
        var attempt = 0
        while (currentCoroutineContext().isActive) {
            val s = settings.value
            if (s.host.isBlank() && s.tunnelUrl.isBlank()) { state.value = LinkState.Idle; return }
            if (pendingLogin == null && secure.refreshToken == null) {
                state.value = LinkState.AuthFailed("signed_out", "Sign in to connect")
                return
            }
            state.value = LinkState.Connecting(attempt)
            val outcome = try {
                connectOnce()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                AppLog.w("connection attempt failed", e)
                Outcome.Failed(e.message ?: e.javaClass.simpleName)
            }
            active = null
            rttMs.value = null
            val reason = when (outcome) {
                is Outcome.AuthRejected -> return
                is Outcome.Closed -> { attempt = 0; "Connection lost" }
                is Outcome.Failed -> { attempt++; outcome.reason }
            }
            failedAttempts = attempt
            val wait = (outcome as? Outcome.Failed)?.waitMs ?: backoffMs(attempt)
            state.value = LinkState.Offline(reason, (wait / 1000).toInt())
            withTimeoutOrNull(wait) { wake.receive() }
        }
    }

    private fun backoffMs(attempt: Int): Long =
        if (attempt == 0) 700L else minOf(30_000L, 1_000L shl minOf(attempt, 5)) + (0..500).random()

    private fun onWifi(): Boolean = cm.getNetworkCapabilities(cm.activeNetwork)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true

    private suspend fun connectOnce(): Outcome {
        val s = settings.value
        refreshEndpoint(s, secure.pinnedSpki) // result is used by this attempt if it arrives in time, otherwise by the next one
        val profiles = Profiles.build(s, onWifi(), endpointUrl(), paired = secure.pinnedSpki != null)
        if (profiles.isEmpty()) return Outcome.Failed("No address configured")
        val pinned = secure.pinnedSpki
        val pairing = pinned == null
        val raceErrors = mutableListOf<Throwable>()
        val won = connectRace(profiles, pinned, pairing, raceErrors)
        if (won == null) {
            val mismatch = raceErrors.filterIsInstance<ChannelException>().firstOrNull { it.message?.startsWith("This is not the laptop") == true }
            if (mismatch != null) {
                state.value = LinkState.AuthFailed("identity_mismatch", mismatch.message ?: "Different laptop")
                return Outcome.AuthRejected
            }
            return Outcome.Failed("Laptop unreachable")
        }
        val (link, identity) = won
        active = link
        lastRx = SystemClock.elapsedRealtime()
        closedSignal = CompletableDeferred()

        if (pairing) { // nothing is sent until the human has compared the fingerprint
            val decision = CompletableDeferred<Boolean>().also { trustDecision = it }
            state.value = LinkState.NeedsTrust(Wire.fingerprint(identity))
            val accepted = withTimeoutOrNull(5 * 60_000L) { decision.await() } ?: false
            trustDecision = null
            if (!accepted) {
                link.close(1000, "not trusted")
                pendingLogin = null
                state.value = LinkState.AuthFailed("untrusted", "Pairing cancelled")
                return Outcome.AuthRejected
            }
            secure.pinnedSpki = identity
            AppLog.i("pinned laptop identity ${Wire.fingerprintShort(identity)}")
        }

        val login = pendingLogin
        val res = try { authenticate(link, login) } catch (e: Exception) {
            link.cancel()
            return Outcome.Failed(if (e is TimeoutCancellationException) "Authentication timed out" else (e.message ?: "Authentication failed"))
        }
        if (res.str("t") == "auth.fail") {
            val reason = res.str("reason")
            val msg = res.str("message", reason)
            link.close(1000, "auth failed")
            if (reason == "rate_limited" && login == null) return Outcome.Failed(msg, (res.int("retry_after", 20) * 1000L).coerceIn(5_000L, 15 * 60_000L))
            if (reason == "invalid_refresh") secure.clearSession()
            pendingLogin = null
            state.value = LinkState.AuthFailed(reason, msg)
            return Outcome.AuthRejected
        }
        pendingLogin = null
        secure.refreshToken = res.str("refresh")
        // A quick-tunnel address is a bootstrap hint, not a permanent override.
        // Once trusted, discover fresh signed addresses using the pinned laptop key.
        if (Profiles.hostOnly(settings.value.tunnelUrl).endsWith(".trycloudflare.com")) {
            settings.update { it.copy(tunnelUrl = "") }
        }
        res.obj("host")?.let { learnHost(HostInfo.from(it)) }
        everConnected = true
        failedAttempts = 0
        applyPhase(res.obj("host")?.obj("state")?.let { phaseFrom(it) })
        state.value = LinkState.Online(link.profile.name)
        settings.update {
            it.copy(
                lastPath = link.profile.name,
                lastWorkingTunnel = if (link.profile.name.startsWith("TUNNEL")) link.profile.url else it.lastWorkingTunnel,
            )
        }
        AppLog.i("online via ${link.profile.name}")

        coroutineScope {
            val jobs = listOf(launch { heartbeat(link) }, launch { renewTokens(link) }, launch { runCatching { onOnline() } })
            closedSignal!!.await()
            jobs.forEach { it.cancel() }
        }
        return Outcome.Closed
    }

    /** Opens all candidate paths staggered by 350 ms; the first completed handshake wins, the rest are cancelled. */
    private suspend fun connectRace(profiles: List<Profile>, pinned: ByteArray?, pairing: Boolean, errors: MutableList<Throwable>): Pair<Link, ByteArray>? =
        coroutineScope {
            val winner = CompletableDeferred<Pair<Link, ByteArray>?>()
            val jobs = profiles.mapIndexed { i, p ->
                launch {
                    delay(i * 350L)
                    val link = Link(p, pinned, pairing, ::handleJson, ::handleBinary, ::handleClosed)
                    try {
                        val id = link.open(9_000)
                        if (!winner.complete(link to id)) link.close(1000, "lost race")
                    } catch (e: CancellationException) {
                        link.cancel(); throw e
                    } catch (e: Exception) {
                        AppLog.d("path ${p.name} failed: ${e.message}")
                        synchronized(errors) { errors += e }
                        link.cancel()
                    }
                }
            }
            launch { jobs.joinAll(); winner.complete(null) }
            val r = winner.await()
            jobs.forEach { it.cancel() }
            r
        }

    private suspend fun authenticate(link: Link, login: Pair<String, String>?): JSONObject {
        val waiter = CompletableDeferred<JSONObject>().also { authWaiter = it }
        val msg = if (login != null) {
            jsonOf("t" to "auth.login", "username" to login.first, "password" to login.second,
                "device" to jsonOf("id" to settings.deviceId, "name" to "${Build.MANUFACTURER} ${Build.MODEL}".trim(), "model" to Build.MODEL))
        } else {
            jsonOf("t" to "auth.refresh", "refresh" to secure.refreshToken, "device_id" to settings.deviceId)
        }
        if (!link.sendJson(msg)) throw IOException("connection closed")
        try { return withTimeout(15_000) { waiter.await() } } finally { authWaiter = null }
    }

    private fun learnHost(h: HostInfo) {
        host.value = h
        settings.update { st ->
            st.copy(
                laptopName = h.name,
                lanIps = h.lan.map { it.ip }.distinct(), lanBroadcasts = h.lan.map { it.broadcast }.distinct(),
                wakeMacs = (st.wakeMacs + h.lan.map { it.mac } + h.macs).filter { it.isNotBlank() }.distinct(),
            )
        }
    }

    private suspend fun heartbeat(link: Link) {
        while (currentCoroutineContext().isActive) {
            link.sendJson(jsonOf("t" to "ping", "ts" to SystemClock.elapsedRealtime(), "rtt" to (rttMs.value ?: 0)))
            delay(if (fastPing()) 3_000L else 12_000L)
            if (SystemClock.elapsedRealtime() - lastRx > 40_000L) {
                AppLog.w("no data for 40 s; reconnecting")
                link.cancel()
                return
            }
        }
    }

    private suspend fun renewTokens(link: Link) {
        while (currentCoroutineContext().isActive) {
            delay(8 * 60_000L) // access tokens last 15 minutes; the laptop closes sessions that are not renewed
            link.sendJson(jsonOf("t" to "auth.refresh", "refresh" to secure.refreshToken))
        }
    }

    // ------------------------------------------------------------------------------------- inbound routing
    private fun handleJson(link: Link, m: JSONObject) {
        if (link !== active) return // stale sockets must not replace credentials or complete a new login
        lastRx = SystemClock.elapsedRealtime()
        val t = m.str("t")
        when {
            t == "auth.ok" || t == "auth.fail" -> {
                val w = authWaiter
                if (w != null && !w.isCompleted) { w.complete(m); return }
                if (t == "auth.ok") { // in-session token rotation
                    secure.refreshToken = m.str("refresh")
                } else if (link === active) {
                    AppLog.w("token renewal rejected: ${m.str("reason")}")
                    if (m.str("reason") == "invalid_refresh") { secure.clearSession(); state.value = LinkState.AuthFailed("invalid_refresh", "Session expired - sign in again") }
                }
            }
            link !== active -> Unit
            t == "res" -> pending[m.int("id", -1)]?.complete(m)
            t == "pong" -> rttMs.value = (SystemClock.elapsedRealtime() - m.optLong("ts")).toInt().coerceAtLeast(0)
            t == "host.status" -> hostStatus.value = HostStatus(
                m.dbl("cpu"), m.dbl("mem"), m.obj("battery")?.int("percent"), m.obj("battery")?.bool("plugged") ?: false,
                m.optLong("uptime"), m.str("window"),
            )
            t == "host.info" -> m.obj("host")?.let { learnHost(HostInfo.from(it)) }
            t == "host.state" -> applyPhase(phaseFrom(m))
            t.startsWith("ph.") && m.has("id") -> scope.launch { answerPhoneRequest(link, t, m) }
            else -> events.tryEmit(m)
        }
    }

    private suspend fun answerPhoneRequest(link: Link, type: String, m: JSONObject) {
        val id = m.getInt("id")
        val reply = try {
            val h = phoneHandler ?: throw LinkException("unavailable", "Phone control is not ready")
            jsonOf("t" to "res", "id" to id, "ok" to true, "data" to h.handle(type, m))
        } catch (e: LinkException) {
            jsonOf("t" to "res", "id" to id, "ok" to false, "err" to e.code, "msg" to e.message)
        } catch (e: Exception) {
            AppLog.e("phone request $type failed", e)
            jsonOf("t" to "res", "id" to id, "ok" to false, "err" to "internal_error", "msg" to (e.message ?: e.javaClass.simpleName))
        }
        link.sendJson(reply)
    }

    private fun handleBinary(link: Link, payload: ByteArray) {
        if (link !== active) return
        lastRx = SystemClock.elapsedRealtime()
        binary.tryEmit(payload)
    }

    private fun handleClosed(link: Link, code: Int, reason: String) {
        if (link !== active) return
        AppLog.i("link closed ($code ${reason.take(60)})")
        ready.value = false
        pending.values.forEach { it.completeExceptionally(LinkException("offline", "Connection lost")) }
        pending.clear()
        authWaiter?.let { if (!it.isCompleted) it.completeExceptionally(IOException("closed ($code)")) }
        closedSignal?.complete(Unit)
    }

    // ------------------------------------------------------------------------------------ network changes
    private fun registerNetworkCallback() {
        if (netCallbackRegistered) return
        netCallbackRegistered = true
        cm.registerDefaultNetworkCallback(object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                val changed = defaultNet != null && defaultNet != network
                defaultNet = network
                if (changed && isOnline) { AppLog.i("network changed; reconnecting"); active?.cancel() } // pick the best path again
                recomputeUi()
                kick()
            }

            override fun onLost(network: Network) {
                if (network == defaultNet) { defaultNet = null; active?.cancel() }
                recomputeUi()
            }
        })
    }
}
