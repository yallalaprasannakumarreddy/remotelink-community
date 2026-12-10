package com.remotelink.phonecontrol

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Bitmap
import android.graphics.Path
import android.os.Bundle
import android.view.Display
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import com.remotelink.core.AppLog
import kotlin.coroutines.resume
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull

/**
 * The official Android mechanism for assistive input: tap/swipe gestures, Back/Home/Recents, text entry into the
 * focused field and screenshots. It acts only on commands from the paired laptop and only while the phone's
 * "Allow laptop to control this phone" switches are on. It cannot enter your PIN, see password fields or capture
 * FLAG_SECURE windows - Android blocks that by design.
 */
class RemoteAccessibilityService : AccessibilityService() {
    class Stroke(val points: List<Pair<Float, Float>>, val durationMs: Long)

    override fun onServiceConnected() { instance = this; AppLog.i("accessibility service connected") }
    override fun onUnbind(intent: android.content.Intent?): Boolean { instance = null; return super.onUnbind(intent) }
    override fun onAccessibilityEvent(event: AccessibilityEvent?) {}
    override fun onInterrupt() {}

    /** Plays up to 10 simultaneous strokes (taps, swipes, long-presses, pinches). Returns true when completed. */
    suspend fun gesture(strokes: List<Stroke>): Boolean {
        val b = GestureDescription.Builder()
        val maxDur = GestureDescription.getMaxGestureDuration()
        for (s in strokes.take(GestureDescription.getMaxStrokeCount())) {
            val path = Path()
            s.points.forEachIndexed { i, (x, y) -> if (i == 0) path.moveTo(x, y) else path.lineTo(x, y) }
            if (s.points.size == 1) path.lineTo(s.points[0].first + 0.5f, s.points[0].second) // zero-length paths are rejected on some builds
            b.addStroke(GestureDescription.StrokeDescription(path, 0, s.durationMs.coerceIn(1, maxDur)))
        }
        return withTimeoutOrNull(65_000) {
            suspendCancellableCoroutine { c ->
                val ok = dispatchGesture(b.build(), object : GestureResultCallback() {
                    override fun onCompleted(g: GestureDescription?) { if (c.isActive) c.resume(true) }
                    override fun onCancelled(g: GestureDescription?) { if (c.isActive) c.resume(false) }
                }, null)
                if (!ok && c.isActive) c.resume(false)
            }
        } ?: false
    }

    fun global(action: String): Boolean {
        val a = when (action) {
            "back" -> GLOBAL_ACTION_BACK
            "home" -> GLOBAL_ACTION_HOME
            "recents" -> GLOBAL_ACTION_RECENTS
            "notifications" -> GLOBAL_ACTION_NOTIFICATIONS
            "quick_settings" -> GLOBAL_ACTION_QUICK_SETTINGS
            "power" -> GLOBAL_ACTION_POWER_DIALOG
            "lock" -> GLOBAL_ACTION_LOCK_SCREEN
            "screenshot" -> GLOBAL_ACTION_TAKE_SCREENSHOT
            else -> return false
        }
        return performGlobalAction(a)
    }

    private fun focusedInput(): AccessibilityNodeInfo? =
        rootInActiveWindow?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT) ?: findFocus(AccessibilityNodeInfo.FOCUS_INPUT)

    /** op: insert (at the cursor) | backspace | enter. Returns false when no editable field has focus. */
    fun typeText(op: String, text: String): Boolean {
        val node = focusedInput() ?: return false
        if (!node.isEditable) return false
        val cur = if (node.isShowingHintText) "" else node.text?.toString().orEmpty()
        var start = node.textSelectionStart.let { if (it < 0) cur.length else it.coerceIn(0, cur.length) }
        var end = node.textSelectionEnd.let { if (it < 0) cur.length else it.coerceIn(0, cur.length) }
        if (start > end) start = end.also { end = start }
        val (newText, caret) = when (op) {
            "insert" -> (cur.substring(0, start) + text + cur.substring(end)) to (start + text.length)
            "backspace" -> when {
                end > start -> (cur.substring(0, start) + cur.substring(end)) to start
                start > 0 -> (cur.substring(0, start - 1) + cur.substring(end)) to (start - 1)
                else -> cur to 0
            }
            "enter" -> return node.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)
            else -> return false
        }
        val args = Bundle().apply { putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, newText) }
        if (!node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)) return false
        val sel = Bundle().apply {
            putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, caret)
            putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, caret)
        }
        node.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, sel)
        return true
    }

    /** Screenshot without MediaProjection (Android 11+). Rate limited by the system to roughly 3 per second. */
    suspend fun screenshot(): Bitmap? = suspendCancellableCoroutine { c ->
        takeScreenshot(Display.DEFAULT_DISPLAY, mainExecutor, object : TakeScreenshotCallback {
            override fun onSuccess(result: ScreenshotResult) {
                val hw = result.hardwareBuffer
                val bmp = Bitmap.wrapHardwareBuffer(hw, result.colorSpace)?.copy(Bitmap.Config.ARGB_8888, false)
                hw.close()
                if (c.isActive) c.resume(bmp)
            }

            override fun onFailure(errorCode: Int) { if (c.isActive) c.resume(null) }
        })
    }

    companion object {
        @Volatile var instance: RemoteAccessibilityService? = null
    }
}
