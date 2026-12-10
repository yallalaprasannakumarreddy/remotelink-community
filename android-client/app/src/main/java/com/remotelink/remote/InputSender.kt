package com.remotelink.remote

import com.remotelink.core.jsonOf
import com.remotelink.session.LinkClient
import com.remotelink.session.LinkException
import com.remotelink.session.OfflineQueue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONObject

/**
 * Phone -> laptop mouse/keyboard events. Relative moves and wheel deltas are coalesced and flushed at ~60 Hz
 * (one small message per frame instead of one per touch sample); every other event first flushes pending moves
 * so ordering is preserved.
 */
class InputSender(private val link: LinkClient) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val lock = Any()
    private var dx = 0f
    private var dy = 0f
    private var wx = 0f
    private var wy = 0f
    private var ticker: Job? = null

    private fun ensureTicker() {
        if (ticker?.isActive == true) return
        ticker = scope.launch {
            var idle = 0
            while (isActive) {
                delay(16)
                idle = if (flush()) 0 else idle + 1
                if (idle > 30) break
            }
        }
    }

    private fun flush(): Boolean = synchronized(lock) { flushLocked() }

    /** Called with lock held so a discrete event cannot overtake a pending move/wheel frame. */
    private fun flushLocked(): Boolean {
        val mx: Float
        val my: Float
        val sx: Float
        val sy: Float
        mx = dx; my = dy; sx = wx; sy = wy; dx = 0f; dy = 0f; wx = 0f; wy = 0f
        if (mx != 0f || my != 0f) link.send(jsonOf("t" to "in.move", "dx" to mx.toDouble(), "dy" to my.toDouble()))
        if (sx != 0f || sy != 0f) link.send(jsonOf("t" to "in.wheel", "dx" to sx.toDouble(), "dy" to sy.toDouble()))
        return mx != 0f || my != 0f || sx != 0f || sy != 0f
    }

    fun moveRel(ddx: Float, ddy: Float) { synchronized(lock) { dx += ddx; dy += ddy }; ensureTicker() }

    /** Wheel notches: positive dy scrolls up (like a physical wheel rolled away from you). */
    fun wheel(ddx: Float, ddy: Float) { synchronized(lock) { wx += ddx; wy += ddy }; ensureTicker() }

    fun moveAbs(nx: Float, ny: Float) { synchronized(lock) { flushLocked(); link.send(jsonOf("t" to "in.pos", "x" to nx.toDouble(), "y" to ny.toDouble())) } }
    fun button(b: String, down: Boolean) { synchronized(lock) { flushLocked(); link.send(jsonOf("t" to "in.btn", "b" to b, "d" to down)) } }
    fun click(b: String = "left", n: Int = 1) { synchronized(lock) { flushLocked(); link.send(jsonOf("t" to "in.click", "b" to b, "n" to n)) } }
    fun key(vk: Int, down: Boolean) { synchronized(lock) { flushLocked(); link.send(jsonOf("t" to "in.key", "vk" to vk, "d" to down)) } }
    fun tap(vk: Int) { synchronized(lock) { flushLocked(); link.send(jsonOf("t" to "in.key", "vk" to vk, "d" to true)); link.send(jsonOf("t" to "in.key", "vk" to vk, "d" to false)) } }
    fun text(s: String) { if (s.isNotEmpty()) synchronized(lock) { flushLocked(); link.send(jsonOf("t" to "in.text", "s" to s)) } }
    fun chord(mods: List<String>, vk: Int) { synchronized(lock) { flushLocked(); link.send(jsonOf("t" to "in.chord", "mods" to mods, "vk" to vk)) } }
    fun chordChar(mods: List<String>, ch: String) { synchronized(lock) { flushLocked(); link.send(jsonOf("t" to "in.chord", "mods" to mods, "ch" to ch)) } }
    fun releaseAll() { synchronized(lock) { flushLocked(); link.send(jsonOf("t" to "in.release")) } }
}

/** Request/response commands to the laptop (system controls, apps). Safe "set value" commands are queued while offline. */
class Actions(private val link: LinkClient, private val queue: OfflineQueue) {
    sealed interface Result {
        data class Ok(val data: JSONObject) : Result
        data class Queued(val message: String) : Result
        data class Failed(val code: String, val message: String) : Result
    }

    suspend fun run(type: String, data: JSONObject = JSONObject(), timeoutMs: Long = 12_000): Result = try {
        Result.Ok(link.request(type, data, timeoutMs))
    } catch (e: LinkException) {
        if (e.code == "offline" && queue.enqueue(type, data)) Result.Queued("Laptop is offline - will apply when it is back")
        else Result.Failed(e.code, friendly(e))
    }

    suspend fun flushQueue() {
        for ((t, d) in queue.drain()) runCatching { link.request(t, d, 8_000) }
    }

    private fun friendly(e: LinkException) = when (e.code) {
        "offline" -> "The laptop is offline"
        "timeout" -> "The laptop did not answer"
        "disabled_on_laptop" -> "Turned off in the laptop's RemoteLink settings"
        "remote_control_disabled" -> "Remote control is paused on the laptop"
        "confirm_required" -> "Confirmation needed"
        else -> e.message ?: e.code
    }
}
