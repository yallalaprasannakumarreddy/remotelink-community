package com.remotelink.phonecontrol

import android.app.ActivityOptions
import android.app.Notification
import android.app.PendingIntent
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import com.remotelink.RL
import com.remotelink.core.AppLog
import com.remotelink.core.jsonOf
import org.json.JSONObject

/** Mirrors notifications to the paired laptop (when the user allowed it) and lets the laptop dismiss/open them. */
class NotificationMirrorService : NotificationListenerService() {
    override fun onListenerConnected() { instance = this; AppLog.i("notification access connected") }
    override fun onListenerDisconnected() { instance = null }

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        if (!allowed() || !RL.link.isOnline) return
        toJson(sbn)?.let { RL.link.send(jsonOf("t" to "ph.notif.posted").also { o -> it.keys().forEach { k -> o.put(k, it.get(k)) } }) }
    }

    override fun onNotificationRemoved(sbn: StatusBarNotification) {
        if (allowed() && RL.link.isOnline) RL.link.send(jsonOf("t" to "ph.notif.removed", "key" to sbn.key))
    }

    fun snapshot(): List<JSONObject> = try { activeNotifications.orEmpty().mapNotNull { toJson(it) } } catch (e: Exception) { emptyList() }

    fun dismiss(key: String): Boolean = try { cancelNotification(key); true } catch (e: Exception) { false }

    fun open(key: String): Boolean {
        val sbn = activeNotifications?.firstOrNull { it.key == key } ?: return false
        val pi = sbn.notification.contentIntent ?: return false
        val opts = ActivityOptions.makeBasic().setPendingIntentBackgroundActivityStartMode(ActivityOptions.MODE_BACKGROUND_ACTIVITY_START_ALLOWED)
        return try { pi.send(this, 0, null, null, null, null, opts.toBundle()); true } catch (e: PendingIntent.CanceledException) { false }
    }

    private fun allowed() = RL.settings.value.let { it.allowLaptopControl && it.allowNotifications }

    private fun toJson(sbn: StatusBarNotification): JSONObject? {
        val n = sbn.notification
        if (sbn.packageName == packageName || n.flags and Notification.FLAG_GROUP_SUMMARY != 0) return null
        val ex = n.extras
        val app = try { packageManager.getApplicationLabel(packageManager.getApplicationInfo(sbn.packageName, 0)).toString() } catch (e: Exception) { sbn.packageName }
        return jsonOf(
            "key" to sbn.key, "pkg" to sbn.packageName, "app" to app, "time" to sbn.postTime,
            "ongoing" to (n.flags and Notification.FLAG_ONGOING_EVENT != 0),
            "title" to ex.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty().take(200),
            "text" to (ex.getCharSequence(Notification.EXTRA_BIG_TEXT) ?: ex.getCharSequence(Notification.EXTRA_TEXT))?.toString().orEmpty().take(600),
        )
    }

    companion object {
        @Volatile var instance: NotificationMirrorService? = null
    }
}
