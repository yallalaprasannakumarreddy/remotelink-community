package com.remotelink.core

import android.util.Log
import java.text.SimpleDateFormat
import java.util.ArrayDeque
import java.util.Date
import java.util.Locale

/** Logcat + in-memory ring buffer (shown in Settings > Diagnostics). Never log passwords or tokens. */
object AppLog {
    private const val TAG = "RemoteLink"
    private val lines = ArrayDeque<String>()
    private val fmt = SimpleDateFormat("HH:mm:ss", Locale.US)

    @Synchronized
    private fun add(level: String, msg: String) {
        lines.addLast("${fmt.format(Date())} $level $msg")
        while (lines.size > 400) lines.removeFirst()
    }

    fun d(msg: String) { Log.d(TAG, msg); add("D", msg) }
    fun i(msg: String) { Log.i(TAG, msg); add("I", msg) }
    fun w(msg: String, t: Throwable? = null) { Log.w(TAG, msg, t); add("W", msg + (t?.let { " (${it.javaClass.simpleName}: ${it.message})" } ?: "")) }
    fun e(msg: String, t: Throwable? = null) { Log.e(TAG, msg, t); add("E", msg + (t?.let { " (${it.javaClass.simpleName}: ${it.message})" } ?: "")) }

    @Synchronized
    fun dump(): String = lines.joinToString("\n")
}
