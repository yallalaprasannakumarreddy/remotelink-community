package com.remotelink.ui.screens

import android.content.Context
import android.text.InputType
import android.view.KeyEvent
import android.view.View
import android.view.inputmethod.BaseInputConnection
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputConnection
import android.view.inputmethod.InputMethodManager
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import com.remotelink.RL
import com.remotelink.remote.Vk
import com.remotelink.remote.androidKeyToVk
import com.remotelink.ui.components.HudButton
import com.remotelink.ui.components.HudTopBar
import com.remotelink.ui.components.LiveScreenView
import com.remotelink.ui.components.ModeBar
import com.remotelink.ui.components.hudFieldColors
import com.remotelink.ui.theme.Hud

/**
 * An invisible text editor whose only job is to receive what the phone keyboard produces and hand it over as events.
 * Suggestions are disabled and IME composition is converted into "backspace + retype" so the laptop always shows
 * exactly what you type, with any keyboard app.
 */
class KeyCaptureView(context: Context) : View(context) {
    interface Listener { fun onText(s: String); fun onVk(vk: Int) }

    var listener: Listener? = null
    private var composing = ""

    init { isFocusable = true; isFocusableInTouchMode = true }

    override fun onCheckIsTextEditor() = true

    private fun applyComposing(new: String) {
        var common = 0
        while (common < composing.length && common < new.length && composing[common] == new[common]) common++
        repeat(composing.length - common) { listener?.onVk(Vk.BACK) }
        if (new.length > common) listener?.onText(new.substring(common))
        composing = new
    }

    override fun onCreateInputConnection(outAttrs: EditorInfo): InputConnection {
        outAttrs.inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        outAttrs.imeOptions = EditorInfo.IME_FLAG_NO_FULLSCREEN or EditorInfo.IME_FLAG_NO_EXTRACT_UI or EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING or EditorInfo.IME_ACTION_NONE
        composing = ""
        return object : BaseInputConnection(this, false) {
            override fun setComposingText(text: CharSequence, newCursorPosition: Int): Boolean { applyComposing(text.toString()); return true }
            override fun commitText(text: CharSequence, newCursorPosition: Int): Boolean { applyComposing(text.toString()); composing = ""; return true }
            override fun finishComposingText(): Boolean { composing = ""; return true }
            override fun deleteSurroundingText(beforeLength: Int, afterLength: Int): Boolean {
                val fromComposing = minOf(beforeLength, composing.length)
                composing = composing.dropLast(fromComposing)
                repeat(beforeLength) { listener?.onVk(Vk.BACK) }
                repeat(afterLength) { listener?.onVk(Vk.DELETE) }
                return true
            }
            override fun performEditorAction(editorAction: Int): Boolean { listener?.onVk(Vk.ENTER); return true }
            override fun sendKeyEvent(event: KeyEvent): Boolean {
                if (event.action != KeyEvent.ACTION_DOWN) return true
                val vk = androidKeyToVk(event.keyCode)
                if (vk != null) listener?.onVk(vk) else if (event.unicodeChar != 0) listener?.onText(String(Character.toChars(event.unicodeChar)))
                return true
            }
        }
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent): Boolean { // hardware / Bluetooth keyboards
        val vk = androidKeyToVk(keyCode)
        if (vk != null) { listener?.onVk(vk); return true }
        if (event.unicodeChar != 0) { listener?.onText(String(Character.toChars(event.unicodeChar))); return true }
        return super.onKeyDown(keyCode, event)
    }
}

@Composable
fun KeyboardScreen(onBack: () -> Unit, onMode: (String) -> Unit) {
    val ctx = LocalContext.current
    var kbOn by remember { mutableStateOf(true) }
    var ctrl by remember { mutableStateOf(false) }
    var alt by remember { mutableStateOf(false) }
    var shift by remember { mutableStateOf(false) }
    var win by remember { mutableStateOf(false) }
    var pasteText by remember { mutableStateOf("") }
    val holder = remember { arrayOfNulls<KeyCaptureView>(1) }
    val input = RL.input

    DisposableEffect(Unit) {
        RL.video.acquire("keys")
        onDispose { RL.video.release("keys"); RL.input.releaseAll() }
    }

    val mods = rememberUpdatedState(listOfNotNull("ctrl".takeIf { ctrl }, "alt".takeIf { alt }, "shift".takeIf { shift }, "win".takeIf { win }))
    fun clearLatches() { ctrl = false; alt = false; shift = false; win = false }
    fun sendVk(vk: Int) {
        val m = mods.value
        if (m.isEmpty()) input.tap(vk) else { input.chord(m, vk); clearLatches() }
    }

    val listener = remember {
        object : KeyCaptureView.Listener {
            override fun onText(s: String) {
                val m = mods.value
                if (m.isNotEmpty() && s.length == 1) { input.chordChar(m, s); clearLatches() } else input.text(s)
            }

            override fun onVk(vk: Int) = sendVk(vk)
        }
    }

    LaunchedEffect(kbOn) {
        kotlinx.coroutines.delay(200) // the AndroidView below is attached by now
        val v = holder[0] ?: return@LaunchedEffect
        val imm = ctx.getSystemService(InputMethodManager::class.java)
        if (kbOn) { v.requestFocus(); imm.showSoftInput(v, InputMethodManager.SHOW_IMPLICIT) } else imm.hideSoftInputFromWindow(v.windowToken, 0)
    }

    Column(Modifier.fillMaxSize().statusBarsPadding().imePadding()) {
        HudTopBar("Keyboard", onBack) { HudButton(if (kbOn) "Keyboard on" else "Keyboard off", { kbOn = !kbOn }, primary = kbOn) }
        LiveScreenView(Modifier.fillMaxWidth().weight(1f))
        AndroidView(factory = { c -> KeyCaptureView(c).also { it.listener = listener; holder[0] = it } }, modifier = Modifier.size(1.dp))

        Column(Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                HudButton("Ctrl", { ctrl = !ctrl }, Modifier.weight(1f), primary = ctrl)
                HudButton("Alt", { alt = !alt }, Modifier.weight(1f), primary = alt)
                HudButton("Shift", { shift = !shift }, Modifier.weight(1f), primary = shift)
                HudButton("Win", { win = !win }, Modifier.weight(1f), primary = win)
                HudButton("Esc", { sendVk(Vk.ESC) }, Modifier.weight(1f))
                HudButton("Tab", { sendVk(Vk.TAB) }, Modifier.weight(1f))
            }
            Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf("←" to Vk.LEFT, "↑" to Vk.UP, "↓" to Vk.DOWN, "→" to Vk.RIGHT, "Home" to Vk.HOME, "End" to Vk.END, "PgUp" to Vk.PGUP,
                    "PgDn" to Vk.PGDN, "Del" to Vk.DELETE, "Ins" to Vk.INSERT, "PrtSc" to Vk.PRTSC).forEach { (l, vk) -> HudButton(l, { sendVk(vk) }) }
                (1..12).forEach { n -> HudButton("F$n", { sendVk(Vk.f(n)) }) }
            }
            Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf("Copy" to ("ctrl" to Vk.C), "Paste" to ("ctrl" to Vk.V), "Cut" to ("ctrl" to Vk.X), "Undo" to ("ctrl" to Vk.Z), "Select all" to ("ctrl" to Vk.A),
                    "Win+D" to ("win" to Vk.D), "Lock" to ("win" to Vk.L)).forEach { (l, c) -> HudButton(l, { input.chord(listOf(c.first), c.second) }) }
                HudButton("Alt+Tab", { input.chord(listOf("alt"), Vk.TAB) })
                HudButton("Task Mgr", { input.chord(listOf("ctrl", "shift"), Vk.ESC) })
                HudButton("Alt+F4", { input.chord(listOf("alt"), Vk.f(4)) }, danger = true)
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                OutlinedTextField(
                    value = pasteText, onValueChange = { pasteText = it }, modifier = Modifier.weight(1f), singleLine = false, maxLines = 3,
                    placeholder = { Text("Type or paste text to send in one go", style = MaterialTheme.typography.bodySmall, color = Hud.Dim) },
                    colors = hudFieldColors(), keyboardOptions = KeyboardOptions.Default,
                )
                HudButton("Send", { input.text(pasteText); pasteText = "" }, primary = true, enabled = pasteText.isNotEmpty())
            }
        }
        ModeBar("keyboard", onMode)
    }
}
