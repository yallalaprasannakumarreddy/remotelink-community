package com.remotelink.phonecontrol

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import com.remotelink.R
import com.remotelink.RL
import com.remotelink.core.AppLog

/** Foreground service required by Android while a MediaProjection (screen capture) session exists. */
class ScreenCaptureService : Service() {
    private var projection: MediaProjection? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) { shutdown(); return START_NOT_STICKY }
        val code = intent?.getIntExtra(EXTRA_CODE, 0) ?: 0
        @Suppress("DEPRECATION") val data: Intent? = intent?.getParcelableExtra(EXTRA_DATA)
        if (data == null) { stopSelf(); return START_NOT_STICKY }

        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel("capture", "Screen sharing", NotificationManager.IMPORTANCE_LOW))
        val n: Notification = NotificationCompat.Builder(this, "capture").setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("RemoteLink").setContentText("Screen capture is allowed for your laptop").setOngoing(true).build()
        ServiceCompat.startForeground(this, 2, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)

        val mpm = getSystemService(MediaProjectionManager::class.java)
        val mp = mpm?.getMediaProjection(code, data) ?: run { stopSelf(); return START_NOT_STICKY }
        mp.registerCallback(object : MediaProjection.Callback() { // mandatory on Android 14+ before creating a display
            override fun onStop() { AppLog.i("projection stopped"); RL.phoneScreen.detach(); stopSelf() }
        }, Handler(Looper.getMainLooper()))
        projection = mp
        RL.phoneScreen.attach(mp)
        return START_NOT_STICKY
    }

    private fun shutdown() {
        RL.phoneScreen.detach()
        stopSelf()
    }

    override fun onDestroy() {
        RL.phoneScreen.detach()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        const val ACTION_STOP = "com.remotelink.CAPTURE_STOP"
        private const val EXTRA_CODE = "code"
        private const val EXTRA_DATA = "data"
        fun start(ctx: Context, resultCode: Int, data: Intent) =
            ctx.startForegroundService(Intent(ctx, ScreenCaptureService::class.java).putExtra(EXTRA_CODE, resultCode).putExtra(EXTRA_DATA, data))

        fun stop(ctx: Context) { RL.phoneScreen.detach(); ctx.stopService(Intent(ctx, ScreenCaptureService::class.java)) }
    }
}
