package com.remotelink.phonecontrol

import android.app.KeyguardManager
import android.content.Context
import android.content.Intent
import android.media.AudioManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.BatteryManager
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import android.util.Base64
import android.view.KeyEvent
import com.remotelink.core.int
import com.remotelink.core.jsonOf
import com.remotelink.core.objects
import com.remotelink.core.str
import com.remotelink.session.LinkClient
import com.remotelink.session.LinkException
import com.remotelink.session.LinkState
import com.remotelink.session.PhoneRequestHandler
import com.remotelink.settings.SettingsStore
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

/**
 * Laptop -> phone commands ("ph.*"). Every command is checked against the switches in the phone's Settings and
 * against the special permissions the user granted; if Android does not allow something the reply says so
 * (nothing is faked).
 */
class PhoneCommands(
    private val ctx: Context, private val link: LinkClient, private val settings: SettingsStore, private val screen: PhoneScreenStreamer,
) : PhoneRequestHandler {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private var statusJob: Job? = null

    private fun need(flag: Boolean, what: String) {
        if (!flag) throw LinkException("disabled_on_phone", "$what is turned off in RemoteLink on the phone")
    }

    private fun a11y() = RemoteAccessibilityService.instance
        ?: throw LinkException("needs_permission", "Phone taps and typing are unavailable in this version")

    override suspend fun handle(type: String, msg: JSONObject): JSONObject {
        val s = settings.value
        if (!s.allowLaptopControl) throw LinkException("disabled_on_phone", "'Allow laptop to control this phone' is off on the phone")
        OverlayIndicator.pulse(ctx)
        return when (type) {
            "ph.info" -> info()
            "ph.screen.start" -> {
                need(s.allowView, "Screen viewing")
                val src = screen.start(msg.int("fps", 8), msg.int("quality", 60))
                val (w, h) = screen.screenSize()
                jsonOf("source" to src, "width" to w, "height" to h)
            }
            "ph.screen.stop" -> { screen.stop(); JSONObject() }
            "ph.screenshot" -> {
                need(s.allowView, "Screen viewing")
                val (jpeg, w, h) = screen.screenshotJpeg() ?: throw LinkException("needs_permission", "Phone screenshots are unavailable in this version; use screen capture for a live view")
                jsonOf("image" to Base64.encodeToString(jpeg, Base64.NO_WRAP), "mime" to "image/jpeg", "w" to w, "h" to h)
            }
            "ph.gesture" -> { need(s.allowInput, "Touch control"); gesture(msg) }
            "ph.global" -> {
                need(s.allowInput, "Touch control")
                if (!a11y().global(msg.str("action"))) throw LinkException("failed", "Android refused that action")
                JSONObject()
            }
            "ph.text" -> {
                need(s.allowInput, "Touch control")
                if (!a11y().typeText(msg.str("op", "insert"), msg.str("s"))) throw LinkException("no_focus", "No text field is focused on the phone")
                JSONObject()
            }
            "ph.app.list" -> { need(s.allowDevice, "Device control"); jsonOf("apps" to listApps()) }
            "ph.app.launch" -> { need(s.allowDevice, "Device control"); launch(msg.str("pkg")); JSONObject() }
            "ph.notif.list" -> {
                need(s.allowNotifications, "Notification access")
                val svc = NotificationMirrorService.instance ?: throw LinkException("needs_permission", "Grant notification access on the phone")
                jsonOf("items" to JSONArray(svc.snapshot().filterNot { it.optBoolean("ongoing") }))
            }
            "ph.notif.dismiss" -> {
                need(s.allowNotifications, "Notification access")
                if (NotificationMirrorService.instance?.dismiss(msg.str("key")) != true) throw LinkException("failed", "Could not dismiss")
                JSONObject()
            }
            "ph.notif.open" -> {
                need(s.allowNotifications, "Notification access")
                if (NotificationMirrorService.instance?.open(msg.str("key")) != true) throw LinkException("failed", "Android did not allow opening it (the notification may be gone)")
                JSONObject()
            }
            "ph.volume" -> { need(s.allowDevice, "Device control"); setVolume(msg.int("level")); JSONObject() }
            "ph.media" -> { need(s.allowDevice, "Device control"); media(msg.str("action")); JSONObject() }
            "ph.brightness" -> { need(s.allowDevice, "Device control"); setBrightness(msg.int("level")); JSONObject() }
            "ph.wake_screen" -> { need(s.allowDevice, "Device control"); wakeScreen(); JSONObject() }
            else -> throw LinkException("unknown_type", "Unknown phone command")
        }
    }

    // --------------------------------------------------------------------------------------------- commands
    private suspend fun gesture(m: JSONObject): JSONObject {
        val (w, h) = screen.screenSize()
        val strokes = (m.optJSONArray("strokes") ?: throw LinkException("bad_param", "strokes")).objects().take(10).map { st ->
            val pts = st.optJSONArray("pts") ?: throw LinkException("bad_param", "pts")
            val pairs = (0 until pts.length().coerceAtMost(200)).map {
                val p = pts.getJSONArray(it)
                (p.getDouble(0).coerceIn(0.0, 1.0) * (w - 1)).toFloat() to (p.getDouble(1).coerceIn(0.0, 1.0) * (h - 1)).toFloat()
            }
            RemoteAccessibilityService.Stroke(pairs, st.optLong("dur", 60))
        }
        if (strokes.isEmpty()) throw LinkException("bad_param", "no strokes")
        val ok = a11y().gesture(strokes)
        if (!ok) throw LinkException("cancelled", "The gesture was cancelled (screen locked or another touch interrupted it)")
        return JSONObject()
    }

    private fun listApps(): JSONArray {
        val pm = ctx.packageManager
        val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val list = pm.queryIntentActivities(intent, 0).map { it.loadLabel(pm).toString() to it.activityInfo.packageName }
            .distinctBy { it.second }.sortedBy { it.first.lowercase() }
        return JSONArray(list.map { jsonOf("label" to it.first, "pkg" to it.second) })
    }

    private fun launch(pkg: String) {
        val i = ctx.packageManager.getLaunchIntentForPackage(pkg) ?: throw LinkException("not_found", "No such app")
        try {
            ctx.startActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (e: Exception) {
            throw LinkException("blocked", "Android blocked starting the app from the background. Allow 'Display over other apps' for RemoteLink.")
        }
    }

    private fun audio() = ctx.getSystemService(AudioManager::class.java)

    private fun setVolume(level: Int) {
        val a = audio()
        a.setStreamVolume(AudioManager.STREAM_MUSIC, (level.coerceIn(0, 100) * a.getStreamMaxVolume(AudioManager.STREAM_MUSIC) / 100), 0)
    }

    private fun media(action: String) {
        val code = when (action) {
            "play_pause" -> KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE
            "next" -> KeyEvent.KEYCODE_MEDIA_NEXT
            "prev" -> KeyEvent.KEYCODE_MEDIA_PREVIOUS
            else -> throw LinkException("bad_param", "action")
        }
        val a = audio()
        a.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, code))
        a.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, code))
    }

    private fun setBrightness(level: Int) {
        if (!Settings.System.canWrite(ctx)) throw LinkException("needs_permission", "Allow 'Modify system settings' for RemoteLink on the phone")
        val cr = ctx.contentResolver
        Settings.System.putInt(cr, Settings.System.SCREEN_BRIGHTNESS_MODE, Settings.System.SCREEN_BRIGHTNESS_MODE_MANUAL)
        Settings.System.putInt(cr, Settings.System.SCREEN_BRIGHTNESS, (level.coerceIn(1, 100) * 255 / 100))
    }

    @Suppress("DEPRECATION")
    private fun wakeScreen() {
        val pm = ctx.getSystemService(PowerManager::class.java)
        pm.newWakeLock(PowerManager.SCREEN_BRIGHT_WAKE_LOCK or PowerManager.ACQUIRE_CAUSES_WAKEUP or PowerManager.ON_AFTER_RELEASE, "RemoteLink:wake").acquire(4_000)
    }

    // ------------------------------------------------------------------------------------------------ status
    private fun info(): JSONObject {
        val (w, h) = screen.screenSize()
        val bm = ctx.getSystemService(BatteryManager::class.java)
        val a = audio()
        val br = try { Settings.System.getInt(ctx.contentResolver, Settings.System.SCREEN_BRIGHTNESS) * 100 / 255 } catch (e: Exception) { null }
        return jsonOf(
            "model" to "${Build.MANUFACTURER} ${Build.MODEL}", "android" to "Android ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})",
            "width" to w, "height" to h, "battery" to bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY),
            "charging" to bm.isCharging, "screen_on" to ctx.getSystemService(PowerManager::class.java).isInteractive,
            "locked" to ctx.getSystemService(KeyguardManager::class.java).isKeyguardLocked, "network" to network(),
            "volume" to a.getStreamVolume(AudioManager.STREAM_MUSIC) * 100 / a.getStreamMaxVolume(AudioManager.STREAM_MUSIC),
            "brightness" to br,
            "perms" to jsonOf("accessibility" to (RemoteAccessibilityService.instance != null),
                "notifications" to (NotificationMirrorService.instance != null), "projection" to screen.projectionActive.value,
                "overlay" to Settings.canDrawOverlays(ctx), "write_settings" to Settings.System.canWrite(ctx)),
        )
    }

    private fun network(): String {
        val cm = ctx.getSystemService(ConnectivityManager::class.java)
        val c = cm.getNetworkCapabilities(cm.activeNetwork) ?: return "offline"
        return when {
            c.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "Wi-Fi"
            c.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "mobile data"
            c.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> "ethernet"
            else -> "online"
        }
    }

    /** Called whenever the link becomes online: pushes the phone's status to the laptop every 20 s while connected. */
    fun onLinkOnline() {
        statusJob?.cancel()
        statusJob = scope.launch {
            while (isActive && link.state.value is LinkState.Online) {
                if (settings.value.allowLaptopControl) {
                    val o = info()
                    o.put("t", "ph.status")
                    link.send(o)
                }
                delay(20_000)
            }
        }
    }
}
