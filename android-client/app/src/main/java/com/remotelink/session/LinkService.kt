package com.remotelink.session

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import com.remotelink.MainActivity
import com.remotelink.R
import com.remotelink.RL
import com.remotelink.core.AppLog
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch

/** Foreground service that keeps the encrypted link to the laptop alive (also makes laptop -> phone control possible). */
class LinkService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    override fun onCreate() {
        super.onCreate()
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CHANNEL, "Laptop link", NotificationManager.IMPORTANCE_LOW).apply {
            description = "Shows whether RemoteLink is connected to your laptop"
            setShowBadge(false)
        })
        ServiceCompat.startForeground(this, ID, build("Starting…"), ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        RL.link.start()
        scope.launch {
            // the notification follows the same single state the app shows: "Online" only while the desktop is controllable
            kotlinx.coroutines.flow.combine(RL.link.state, RL.link.uiState) { s, ui -> s to ui }.collect { (s, ui) ->
                val text = when (s) {
                    is LinkState.Online -> if (ui.controllable) "Online · ${s.path.lowercase()} · ${RL.link.host.value?.name ?: "laptop"}"
                                           else "${ui.title} · ${RL.link.host.value?.name ?: "laptop"}"
                    is LinkState.Connecting -> "Connecting…"
                    is LinkState.Offline -> if (ui.ui == com.remotelink.session.HostUi.SLEEPING || ui.ui == com.remotelink.session.HostUi.POWERED_OFF || ui.ui == com.remotelink.session.HostUi.WAKING)
                        "${ui.title} · reconnects automatically" else "Offline · retrying in ${s.retryInSec}s"
                    is LinkState.NeedsTrust -> "Waiting for you to confirm the laptop"
                    is LinkState.AuthFailed -> "Sign-in needed"
                    LinkState.Idle -> "Idle"
                }
                getSystemService(NotificationManager::class.java).notify(ID, build(text))
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            RL.link.stop()
            stopSelf()
            return START_NOT_STICKY
        }
        return START_STICKY
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun build(text: String): Notification {
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val stop = PendingIntent.getService(this, 1, Intent(this, LinkService::class.java).setAction(ACTION_STOP), PendingIntent.FLAG_IMMUTABLE)
        return NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification).setContentTitle("RemoteLink").setContentText(text)
            .setOngoing(true).setOnlyAlertOnce(true).setContentIntent(open).setSilent(true)
            .addAction(0, "Disconnect", stop).build()
    }

    companion object {
        private const val CHANNEL = "link"
        private const val ID = 1
        const val ACTION_STOP = "com.remotelink.STOP"
        fun start(ctx: Context) = ctx.startForegroundService(Intent(ctx, LinkService::class.java))
        fun stop(ctx: Context) { RL.link.stop(); ctx.stopService(Intent(ctx, LinkService::class.java)) }
    }
}

/** Restarts the link after a reboot / app update so the laptop can reach the phone without opening the app. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        RL.ensureInit(context.applicationContext)
        if (RL.settings.value.autostart && RL.link.hasCredentials()) {
            AppLog.i("boot/update: starting link service")
            runCatching { LinkService.start(context) }
        }
    }
}
