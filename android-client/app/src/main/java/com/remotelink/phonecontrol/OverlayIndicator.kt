package com.remotelink.phonecontrol

import android.content.Context
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.Gravity
import android.view.WindowManager
import android.widget.TextView

/**
 * A small always-visible badge while the laptop is controlling or viewing this phone (transparency + safety).
 * It is also what lets Android allow "open this app" requests: apps with a visible overlay window are permitted to
 * start activities from the background. Needs the "Display over other apps" permission; silently skipped without it.
 */
object OverlayIndicator {
    private val main = Handler(Looper.getMainLooper())
    private var view: TextView? = null
    private val hideTask = Runnable { remove() }
    private var holds = 0
    private var appCtx: Context? = null

    /** Show for a while after a command (extends the timer on every command). */
    fun pulse(ctx: Context, holdMs: Long = 25_000) {
        appCtx = ctx.applicationContext
        main.post {
            show()
            if (holds == 0) { main.removeCallbacks(hideTask); main.postDelayed(hideTask, holdMs) }
        }
    }

    /** Keep visible while something long-running (screen streaming) is active. */
    fun hold(ctx: Context) { appCtx = ctx.applicationContext; main.post { holds++; main.removeCallbacks(hideTask); show() } }
    fun release() { main.post { holds = (holds - 1).coerceAtLeast(0); if (holds == 0) main.postDelayed(hideTask, 5_000) } }

    private fun show() {
        val ctx = appCtx ?: return
        if (view != null || !Settings.canDrawOverlays(ctx)) return
        val dp = ctx.resources.displayMetrics.density
        val tv = TextView(ctx).apply {
            text = "●  LAPTOP LINK ACTIVE"
            setTextColor(Color.parseColor("#3FE0FF"))
            textSize = 10f
            letterSpacing = 0.12f
            setPadding((10 * dp).toInt(), (4 * dp).toInt(), (10 * dp).toInt(), (4 * dp).toInt())
            background = GradientDrawable().apply { cornerRadius = 4 * dp; setColor(Color.parseColor("#E6050C15")); setStroke((1 * dp).toInt(), Color.parseColor("#3FE0FF")) }
        }
        val lp = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT,
        ).apply { gravity = Gravity.TOP or Gravity.END; x = (8 * dp).toInt(); y = (28 * dp).toInt() }
        try {
            ctx.getSystemService(WindowManager::class.java).addView(tv, lp)
            view = tv
        } catch (e: Exception) { /* permission revoked meanwhile */ }
    }

    private fun remove() {
        val v = view ?: return
        view = null
        try { appCtx?.getSystemService(WindowManager::class.java)?.removeView(v) } catch (e: Exception) { }
    }
}
