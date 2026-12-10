package com.remotelink.session

import android.content.Context
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import org.json.JSONObject

/**
 * Queue for non-destructive, idempotent "set this value" commands issued while the laptop is unreachable.
 * Latest value per command wins, entries expire after 10 minutes, and ONLY the whitelist below can be queued:
 * input, power, lock, app-close and anything else dangerous or time-sensitive is never queued.
 */
class OfflineQueue(context: Context) {
    private val prefs = context.getSharedPreferences("rl_queue", Context.MODE_PRIVATE)
    private val _size = MutableStateFlow(load().length())
    val size: StateFlow<Int> get() = _size

    private fun load(): JSONObject = try { JSONObject(prefs.getString("q", "{}")!!) } catch (e: Exception) { JSONObject() }

    @Synchronized
    fun enqueue(type: String, data: JSONObject): Boolean {
        if (type !in QUEUEABLE) return false
        val q = load()
        q.put(type, JSONObject().put("data", data).put("ts", System.currentTimeMillis()))
        prefs.edit().putString("q", q.toString()).apply()
        _size.value = q.length()
        return true
    }

    /** Returns the still-valid entries and empties the queue. */
    @Synchronized
    fun drain(): List<Pair<String, JSONObject>> {
        val q = load()
        val now = System.currentTimeMillis()
        val out = q.keys().asSequence().mapNotNull { k ->
            val e = q.getJSONObject(k)
            if (now - e.getLong("ts") <= TTL_MS) k to e.getJSONObject("data") else null
        }.toList()
        prefs.edit().remove("q").apply()
        _size.value = 0
        return out
    }

    companion object {
        val QUEUEABLE = setOf("sys.volume.set", "sys.volume.mute", "sys.brightness.set")
        const val TTL_MS = 10 * 60_000L
    }
}
