package com.remotelink.ui.screens

import android.util.Base64
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.remotelink.RL
import com.remotelink.core.int
import com.remotelink.core.jsonOf
import com.remotelink.core.obj
import com.remotelink.core.strings
import com.remotelink.remote.Actions
import com.remotelink.remote.Vk
import com.remotelink.session.LinkState
import com.remotelink.ui.components.Gallery
import com.remotelink.ui.components.HudButton
import com.remotelink.ui.components.HudPanel
import com.remotelink.ui.components.HudSlider
import com.remotelink.ui.components.HudTopBar
import com.remotelink.ui.components.ModeBar
import com.remotelink.ui.components.toast
import com.remotelink.ui.theme.Hud
import com.remotelink.wake.WakeOnLan
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

@Composable
fun SystemScreen(onBack: () -> Unit, onMode: (String) -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val link by RL.link.state.collectAsStateWithLifecycle()
    val online = link is LinkState.Online
    var volume by remember { mutableFloatStateOf(30f) }
    var brightness by remember { mutableFloatStateOf(60f) }
    var confirm by remember { mutableStateOf<Pair<String, String>?>(null) }
    var cancelSeconds by remember { mutableStateOf(0) }
    var diag by remember { mutableStateOf<String?>(null) }

    suspend fun act(type: String, data: org.json.JSONObject = jsonOf(), ok: String? = null) {
        when (val r = RL.actions.run(type, data)) {
            is Actions.Result.Ok -> { ok?.let { ctx.toast(it) } }
            is Actions.Result.Queued -> ctx.toast(r.message)
            is Actions.Result.Failed -> ctx.toast(r.message)
        }
    }

    LaunchedEffect(online) {
        if (!online) return@LaunchedEffect
        (RL.actions.run("sys.volume.get") as? Actions.Result.Ok)?.data?.obj("volume")?.let { volume = it.int("level", 30).toFloat() }
        (RL.actions.run("sys.brightness.get") as? Actions.Result.Ok)?.data?.let { if (!it.isNull("brightness")) brightness = it.int("brightness", 60).toFloat() }
    }
    LaunchedEffect(cancelSeconds) { if (cancelSeconds > 0) { delay(1000); cancelSeconds-- } }

    Column(Modifier.fillMaxSize().statusBarsPadding()) {
        HudTopBar("System controls", onBack)
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(12.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            if (!online) {
                HudPanel(title = "Laptop offline", accent = Hud.Amber.copy(alpha = 0.6f)) {
                    Text("Volume and brightness changes are queued and applied when it is back. Power, lock and input are never queued.", style = MaterialTheme.typography.bodyMedium, color = Hud.Dim)
                    HudButton("Wake laptop", { scope.launch { ctx.toast(WakeOnLan.send(ctx, RL.settings.value).note) } }, Modifier.fillMaxWidth(), primary = true)
                }
            }
            HudPanel(title = "Sound") {
                HudSlider("Volume", volume, { v -> volume = v; scope.launch { act("sys.volume.set", jsonOf("level" to v.toInt())) } })
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    HudButton("Mute", { scope.launch { act("sys.volume.mute", jsonOf("muted" to true)) } }, Modifier.weight(1f))
                    HudButton("Unmute", { scope.launch { act("sys.volume.mute", jsonOf("muted" to false)) } }, Modifier.weight(1f))
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    HudButton("⏮", { scope.launch { act("sys.media", jsonOf("action" to "prev")) } }, Modifier.weight(1f))
                    HudButton("⏯", { scope.launch { act("sys.media", jsonOf("action" to "play_pause")) } }, Modifier.weight(1f), primary = true)
                    HudButton("⏭", { scope.launch { act("sys.media", jsonOf("action" to "next")) } }, Modifier.weight(1f))
                }
            }
            HudPanel(title = "Display") {
                HudSlider("Brightness", brightness, { v -> brightness = v; scope.launch { act("sys.brightness.set", jsonOf("level" to v.toInt())) } }, 1f..100f)
                HudButton("Screenshot to this phone", {
                    scope.launch {
                        val r = RL.actions.run("sys.screenshot", jsonOf("monitor" to RL.video.monitor.value), 25_000)
                        if (r is Actions.Result.Ok) ctx.toast(if (Gallery.saveJpeg(ctx, Base64.decode(r.data.optString("image"), Base64.DEFAULT))) "Saved to Pictures/RemoteLink" else "Could not save")
                        else ctx.toast("Screenshot failed")
                    }
                }, Modifier.fillMaxWidth())
            }
            HudPanel(title = "Shortcuts") {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    HudButton("Task view", { RL.input.chord(listOf("win"), Vk.TAB) }, Modifier.weight(1f))
                    HudButton("Desktop", { RL.input.chord(listOf("win"), Vk.D) }, Modifier.weight(1f))
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    HudButton("Task manager", { RL.input.chord(listOf("ctrl", "shift"), Vk.ESC) }, Modifier.weight(1f))
                    HudButton("Snip", { RL.input.chord(listOf("win", "shift"), 0x53) }, Modifier.weight(1f))
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    HudButton("Start menu", { RL.input.tap(Vk.WIN) }, Modifier.weight(1f))
                    HudButton("Lock", { scope.launch { act("sys.lock", ok = "Laptop locked") } }, Modifier.weight(1f))
                }
            }
            HudPanel(title = "Power", accent = Hud.Red.copy(alpha = 0.4f)) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    HudButton("Sleep", { confirm = "sys.sleep" to "Put the laptop to sleep?" }, Modifier.weight(1f))
                    HudButton("Hibernate", { confirm = "sys.hibernate" to "Hibernate the laptop?" }, Modifier.weight(1f))
                    HudButton("Sign out", { confirm = "sys.signout" to "Sign out of Windows? Unsaved work in open apps can be lost." }, Modifier.weight(1f))
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    HudButton("Restart", { confirm = "sys.restart" to "Restart the laptop in 10 seconds?" }, Modifier.weight(1f), danger = true)
                    HudButton("Shut down", { confirm = "sys.shutdown" to "Shut the laptop down in 10 seconds? You will not be able to turn it back on remotely unless Wake-on-LAN is set up." }, Modifier.weight(1f), danger = true)
                }
                if (cancelSeconds > 0) HudButton("Cancel pending restart / shutdown ($cancelSeconds)", {
                    scope.launch { act("sys.power.cancel", ok = "Cancelled"); cancelSeconds = 0 }
                }, Modifier.fillMaxWidth(), primary = true)
            }
            HudPanel(title = "Wake-on-LAN") {
                Text("Check whether this laptop's hardware, BIOS, adapter and power mode can wake from sleep, and what to fix.", style = MaterialTheme.typography.bodySmall, color = Hud.Dim)
                HudButton("Check wake readiness", {
                    scope.launch {
                        val r = RL.actions.run("sys.wake.diag", timeoutMs = 45_000)
                        diag = if (r is Actions.Result.Ok) (r.data.optJSONArray("notes")?.strings() ?: emptyList()).joinToString("\n\n• ", prefix = "• ")
                        else (r as? Actions.Result.Failed)?.message ?: "Laptop is offline"
                    }
                }, Modifier.fillMaxWidth(), enabled = online)
            }
        }
        ModeBar("system", onMode)
    }

    confirm?.let { (type, text) ->
        AlertDialog(
            onDismissRequest = { confirm = null }, containerColor = Hud.Panel,
            title = { Text("CONFIRM", style = MaterialTheme.typography.titleMedium, color = Hud.Red) },
            text = { Text(text, style = MaterialTheme.typography.bodyMedium, color = Hud.Ink) },
            confirmButton = {
                HudButton("Do it", {
                    confirm = null
                    scope.launch {
                        when (val r = RL.actions.run(type, jsonOf("confirm" to true))) {
                            is Actions.Result.Ok -> { ctx.toast("Sent"); if (type == "sys.restart" || type == "sys.shutdown") cancelSeconds = 10 }
                            is Actions.Result.Failed -> ctx.toast(r.message)
                            is Actions.Result.Queued -> {}
                        }
                    }
                }, danger = true)
            },
            dismissButton = { HudButton("Cancel", { confirm = null }) },
        )
    }
    diag?.let {
        AlertDialog(onDismissRequest = { diag = null }, containerColor = Hud.Panel, confirmButton = { HudButton("Close", { diag = null }) },
            title = { Text("WAKE READINESS", style = MaterialTheme.typography.titleMedium, color = Hud.Cyan) },
            text = { Text(it, style = MaterialTheme.typography.bodyMedium, color = Hud.Ink, modifier = Modifier.verticalScroll(rememberScrollState())) })
    }
}
