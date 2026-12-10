package com.remotelink.settings

import android.content.Context
import java.util.UUID
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

data class AppSettings(
    // connection
    val host: String = "", val port: Int = 8443, val duckdns: String = "", val tunnelUrl: String = "", val username: String = "",
    // streaming
    val preset: String = "auto", val maxFps: Int = 30, val videoMode: String = "auto",
    // touchpad / keyboard
    val padSpeed: Float = 1.4f, val scrollSpeed: Float = 1.0f, val naturalScroll: Boolean = true, val tapToClick: Boolean = true,
    // what the laptop may do to this phone
    val allowLaptopControl: Boolean = true, val allowView: Boolean = true, val allowInput: Boolean = false,
    val allowNotifications: Boolean = true, val allowDevice: Boolean = true,
    val autostart: Boolean = true,
    // wake-on-LAN
    val wakeMacs: List<String> = emptyList(), val wakeHost: String = "", val wakePort: Int = 9,
    // learned from the laptop
    val lanIps: List<String> = emptyList(), val lanBroadcasts: List<String> = emptyList(), val laptopName: String = "",
    val lastPath: String = "",
    // last signed endpoint record that verified (old tunnel URLs expire on their own; see session/EndpointRecord.kt)
    val endpointHost: String = "", val endpointIssued: Long = 0L, val endpointTtl: Long = 0L,
    // Last tunnel path that completed a pinned, authenticated connection; retained as a fallback hint.
    val lastWorkingTunnel: String = "",
)

class SettingsStore(context: Context) {
    private val p = context.getSharedPreferences("rl_settings", Context.MODE_PRIVATE)
    private val _flow = MutableStateFlow(load())
    val flow: StateFlow<AppSettings> get() = _flow
    val value: AppSettings get() = _flow.value

    /** Stable random id of this phone (sent at login; the laptop enrols exactly one phone). */
    val deviceId: String = p.getString("device_id", null) ?: UUID.randomUUID().toString().also { p.edit().putString("device_id", it).apply() }

    private fun list(k: String) = p.getString(k, "")!!.split(",").filter { it.isNotBlank() }

    private fun load() = AppSettings(
        host = p.getString("host", "")!!, port = p.getInt("port", 8443), duckdns = p.getString("duckdns", "")!!,
        tunnelUrl = p.getString("tunnelUrl", "")!!, username = p.getString("username", "")!!,
        preset = p.getString("preset", "auto")!!, maxFps = p.getInt("maxFps", 30), videoMode = p.getString("videoMode", "auto")!!,
        padSpeed = p.getFloat("padSpeed", 1.4f), scrollSpeed = p.getFloat("scrollSpeed", 1.0f),
        naturalScroll = p.getBoolean("naturalScroll", true), tapToClick = p.getBoolean("tapToClick", true),
        allowLaptopControl = p.getBoolean("allowLaptopControl", true), allowView = p.getBoolean("allowView", true),
        allowInput = false, allowNotifications = p.getBoolean("allowNotifications", true),
        allowDevice = p.getBoolean("allowDevice", true), autostart = p.getBoolean("autostart", true),
        wakeMacs = list("wakeMacs"), wakeHost = p.getString("wakeHost", "")!!, wakePort = p.getInt("wakePort", 9),
        lanIps = list("lanIps"), lanBroadcasts = list("lanBroadcasts"), laptopName = p.getString("laptopName", "")!!,
        lastPath = p.getString("lastPath", "")!!,
        endpointHost = p.getString("endpointHost", "")!!, endpointIssued = p.getLong("endpointIssued", 0L), endpointTtl = p.getLong("endpointTtl", 0L),
        lastWorkingTunnel = p.getString("lastWorkingTunnel", "")!!,
    )

    @Synchronized
    fun update(block: (AppSettings) -> AppSettings) {
        val s = block(_flow.value)
        p.edit()
            .putString("host", s.host).putInt("port", s.port).putString("duckdns", s.duckdns).putString("tunnelUrl", s.tunnelUrl)
            .putString("username", s.username).putString("preset", s.preset).putInt("maxFps", s.maxFps).putString("videoMode", s.videoMode)
            .putFloat("padSpeed", s.padSpeed).putFloat("scrollSpeed", s.scrollSpeed).putBoolean("naturalScroll", s.naturalScroll)
            .putBoolean("tapToClick", s.tapToClick).putBoolean("allowLaptopControl", s.allowLaptopControl)
            .putBoolean("allowView", s.allowView).putBoolean("allowInput", s.allowInput)
            .putBoolean("allowNotifications", s.allowNotifications).putBoolean("allowDevice", s.allowDevice)
            .putBoolean("autostart", s.autostart).putString("wakeMacs", s.wakeMacs.joinToString(","))
            .putString("wakeHost", s.wakeHost).putInt("wakePort", s.wakePort).putString("lanIps", s.lanIps.joinToString(","))
            .putString("lanBroadcasts", s.lanBroadcasts.joinToString(",")).putString("laptopName", s.laptopName)
            .putString("lastPath", s.lastPath).putString("endpointHost", s.endpointHost).putLong("endpointIssued", s.endpointIssued)
            .putLong("endpointTtl", s.endpointTtl).putString("lastWorkingTunnel", s.lastWorkingTunnel).apply()
        _flow.value = s
    }
}
