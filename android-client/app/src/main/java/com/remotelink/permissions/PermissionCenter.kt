package com.remotelink.permissions

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.PowerManager
import android.provider.Settings
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import com.remotelink.RL
import com.remotelink.phonecontrol.RemoteAccessibilityService

data class PermState(val id: String, val title: String, val why: String, val enables: String, val granted: Boolean, val needsRestrictedUnlock: Boolean = false)

/** What each special permission is for, whether it is granted, and where to grant it. Nothing is requested silently. */
object PermissionCenter {
    fun list(ctx: Context): List<PermState> {
        val pkg = ctx.packageName
        val notifGranted = ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
        val a11y = Settings.Secure.getString(ctx.contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES).orEmpty()
            .contains("$pkg/com.remotelink.phonecontrol.RemoteAccessibilityService") || RemoteAccessibilityService.instance != null
        return listOf(
            PermState("notifications", "Show notifications", "Android needs this to show the 'connected to laptop' status while RemoteLink runs in the background.",
                "Stable background link", notifGranted),
            PermState("battery", "Run without battery restrictions", "Stops Android (and Samsung/Xiaomi power managers) from putting the link to sleep, so the laptop can always reach the phone.",
                "Reliable reconnect", ctx.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(pkg)),
            PermState("notification_access", "Notification access", "Lets RemoteLink read notifications so your laptop can show, open and dismiss them.",
                "Laptop sees phone notifications", NotificationManagerCompat.getEnabledListenerPackages(ctx).contains(pkg), needsRestrictedUnlock = true),
            PermState("projection", "Screen capture", "Android asks every time the app is restarted. Needed for a smooth live view of the phone on the laptop.",
                "Smooth phone screen on laptop", RL.phoneScreen.projectionActive.value),
            PermState("overlay", "Display over other apps", "Shows a small 'LAPTOP LINK ACTIVE' badge while your laptop is controlling the phone, and lets Android allow 'open app' requests from the background.",
                "Visible indicator, opening apps", Settings.canDrawOverlays(ctx)),
            PermState("write_settings", "Modify system settings", "Only used to change screen brightness when you move the brightness slider on the laptop.",
                "Laptop sets phone brightness", Settings.System.canWrite(ctx)),
        )
    }

    /** Settings screen to open for a permission (notifications / screen capture are requested from the Activity). */
    fun intent(ctx: Context, id: String): Intent? {
        val uri = Uri.parse("package:${ctx.packageName}")
        return when (id) {
            "notification_access" -> Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)
            "overlay" -> Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, uri)
            "write_settings" -> Intent(Settings.ACTION_MANAGE_WRITE_SETTINGS, uri)
            "battery" -> Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, uri)
            "app_info" -> Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, uri)
            else -> null
        }?.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }
}
