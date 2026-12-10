package com.remotelink.core

import org.json.JSONArray
import org.json.JSONObject

/** jsonOf("t" to "ping", "n" to 3) */
fun jsonOf(vararg pairs: Pair<String, Any?>): JSONObject = JSONObject().also { o ->
    pairs.forEach { (k, v) -> o.put(k, if (v is Collection<*>) JSONArray(v) else v) }
}

fun JSONObject.str(key: String, default: String = ""): String = if (has(key) && !isNull(key)) optString(key, default) else default
fun JSONObject.int(key: String, default: Int = 0): Int = optInt(key, default)
fun JSONObject.dbl(key: String, default: Double = 0.0): Double = optDouble(key, default)
fun JSONObject.bool(key: String, default: Boolean = false): Boolean = optBoolean(key, default)
fun JSONObject.obj(key: String): JSONObject? = optJSONObject(key)
fun JSONArray.objects(): List<JSONObject> = (0 until length()).mapNotNull { optJSONObject(it) }
fun JSONArray.strings(): List<String> = (0 until length()).map { optString(it) }
