package com.remotelink

import android.Manifest
import android.graphics.Color
import android.media.projection.MediaProjectionConfig
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.CompositionLocalProvider
import com.remotelink.phonecontrol.ScreenCaptureService
import com.remotelink.ui.AppRoot
import com.remotelink.ui.HostActions
import com.remotelink.ui.LocalHost
import com.remotelink.ui.components.toast
import com.remotelink.ui.theme.RemoteLinkTheme

class MainActivity : ComponentActivity() {
    private val projectionLauncher = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { res ->
        val data = res.data
        if (res.resultCode == RESULT_OK && data != null) ScreenCaptureService.start(this, res.resultCode, data)
        else toast("Screen capture was not allowed")
    }
    private val notificationLauncher = registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
        )
        val host = HostActions(
            requestProjection = {
                val mpm = getSystemService(MediaProjectionManager::class.java)
                // entire-screen capture only (Android 14+ otherwise lets the user pick a single app)
                val intent = if (Build.VERSION.SDK_INT >= 34) mpm.createScreenCaptureIntent(MediaProjectionConfig.createConfigForDefaultDisplay())
                else mpm.createScreenCaptureIntent()
                projectionLauncher.launch(intent)
            },
            requestNotifications = { if (Build.VERSION.SDK_INT >= 33) notificationLauncher.launch(Manifest.permission.POST_NOTIFICATIONS) },
            open = { intent -> runCatching { startActivity(intent) }.onFailure { toast("Could not open that settings screen") } },
        )
        setContent { RemoteLinkTheme { CompositionLocalProvider(LocalHost provides host) { AppRoot() } } }
    }
}
