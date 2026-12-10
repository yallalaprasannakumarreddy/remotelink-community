package com.remotelink.ui.screens

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.remotelink.RL
import com.remotelink.core.bool
import com.remotelink.core.jsonOf
import com.remotelink.core.objects
import com.remotelink.core.str
import com.remotelink.remote.Actions
import com.remotelink.session.LinkState
import com.remotelink.ui.components.ButtonShape
import com.remotelink.ui.components.ChipRow
import com.remotelink.ui.components.HudButton
import com.remotelink.ui.components.HudTopBar
import com.remotelink.ui.components.ModeBar
import com.remotelink.ui.components.hudFieldColors
import com.remotelink.ui.components.toast
import com.remotelink.ui.theme.Hud
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private data class Win(val hwnd: Long, val pid: Int, val title: String, val exe: String, val minimized: Boolean, val maximized: Boolean, val focused: Boolean)
private data class StartApp(val name: String, val id: String)

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun AppsScreen(onBack: () -> Unit, onMode: (String) -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val link by RL.link.state.collectAsStateWithLifecycle()
    val online = link is LinkState.Online
    var tab by remember { mutableStateOf("running") }
    var windows by remember { mutableStateOf<List<Win>>(emptyList()) }
    var apps by remember { mutableStateOf<List<StartApp>>(emptyList()) }
    var query by remember { mutableStateOf("") }
    var runCmd by remember { mutableStateOf("") }
    var endTask by remember { mutableStateOf<Win?>(null) }

    suspend fun call(type: String, data: org.json.JSONObject = jsonOf(), timeout: Long = 15_000): org.json.JSONObject? =
        when (val r = RL.actions.run(type, data, timeout)) {
            is Actions.Result.Ok -> r.data
            is Actions.Result.Failed -> { ctx.toast(r.message); null }
            is Actions.Result.Queued -> null
        }

    suspend fun loadWindows() {
        val d = call("app.windows") ?: return
        windows = d.optJSONArray("windows")?.objects()?.map {
            Win(it.optLong("hwnd"), it.optInt("pid"), it.str("title"), it.str("exe"), it.bool("minimized"), it.bool("maximized"), it.bool("focused"))
        } ?: emptyList()
    }

    LaunchedEffect(online, tab) {
        if (!online) return@LaunchedEffect
        if (tab == "running") while (true) { loadWindows(); delay(3_000) }
        else if (apps.isEmpty()) {
            val d = call("app.start_menu", timeout = 40_000)
            apps = d?.optJSONArray("apps")?.objects()?.map { StartApp(it.str("name"), it.str("id")) } ?: emptyList()
        }
    }

    Column(Modifier.fillMaxSize().statusBarsPadding()) {
        HudTopBar("Applications", onBack)
        Column(Modifier.weight(1f).padding(horizontal = 12.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            ChipRow(listOf("running" to "Open windows", "launch" to "Launch"), tab) { tab = it }
            if (!online) Text("The laptop is offline.", style = MaterialTheme.typography.bodyMedium, color = Hud.Amber)

            if (tab == "running") {
                LazyColumn(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    items(windows, key = { it.hwnd }) { w ->
                        Column(
                            Modifier.fillMaxWidth().clip(ButtonShape).background(if (w.focused) Hud.PanelHi else Hud.Panel)
                                .border(1.dp, if (w.focused) Hud.Cyan else Hud.Line, ButtonShape)
                                .combinedClickable(onClick = { scope.launch { call("app.window", jsonOf("hwnd" to w.hwnd, "action" to "focus")); loadWindows() } },
                                    onLongClick = { endTask = w })
                                .padding(10.dp),
                            verticalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Text(w.title.ifBlank { w.exe }, style = MaterialTheme.typography.bodyLarge, color = Hud.Ink, maxLines = 1)
                            Text(w.exe + if (w.minimized) " · minimised" else "", style = MaterialTheme.typography.bodySmall, color = Hud.Dim)
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                HudButton("Focus", { scope.launch { call("app.window", jsonOf("hwnd" to w.hwnd, "action" to "focus")); loadWindows() } }, Modifier.weight(1f))
                                HudButton(if (w.maximized) "Restore" else "Maximise", {
                                    scope.launch { call("app.window", jsonOf("hwnd" to w.hwnd, "action" to if (w.maximized) "restore" else "maximize")); loadWindows() }
                                }, Modifier.weight(1f))
                                HudButton("Min", { scope.launch { call("app.window", jsonOf("hwnd" to w.hwnd, "action" to "minimize")); loadWindows() } }, Modifier.weight(0.7f))
                                HudButton("Close", { scope.launch { call("app.window", jsonOf("hwnd" to w.hwnd, "action" to "close")); delay(500); loadWindows() } }, Modifier.weight(0.9f), danger = true)
                            }
                        }
                    }
                }
                Text("Tap a window to bring it to the front. Long-press to force-end an app that is stuck.", style = MaterialTheme.typography.bodySmall, color = Hud.Dim)
            } else {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    OutlinedTextField(
                        runCmd, { runCmd = it }, Modifier.weight(1f), singleLine = true, colors = hudFieldColors(),
                        placeholder = { Text("Run… (program, folder, https://…)", style = MaterialTheme.typography.bodySmall, color = Hud.Dim) },
                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Go),
                    )
                    HudButton("Run", { scope.launch { if (call("app.run", jsonOf("command" to runCmd)) != null) { ctx.toast("Started"); runCmd = "" } } }, primary = true, enabled = runCmd.isNotBlank() && online)
                }
                OutlinedTextField(query, { query = it }, Modifier.fillMaxWidth(), singleLine = true, colors = hudFieldColors(), placeholder = { Text("Search installed apps", color = Hud.Dim) })
                LazyColumn(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    items(apps.filter { it.name.contains(query, ignoreCase = true) }.take(150), key = { it.id }) { a ->
                        Row(
                            Modifier.fillMaxWidth().clip(ButtonShape).background(Hud.Panel).border(1.dp, Hud.Line, ButtonShape)
                                .combinedClickable(onClick = { scope.launch { if (call("app.launch", jsonOf("app_id" to a.id)) != null) ctx.toast("Opening ${a.name}") } })
                                .padding(12.dp),
                        ) { Text(a.name, style = MaterialTheme.typography.bodyLarge, color = Hud.Ink) }
                    }
                }
            }
        }
        ModeBar("apps", onMode)
    }

    endTask?.let { w ->
        AlertDialog(
            onDismissRequest = { endTask = null }, containerColor = Hud.Panel,
            title = { Text("END TASK?", style = MaterialTheme.typography.titleMedium, color = Hud.Red) },
            text = { Text("Force-end ${w.exe} (${w.title.take(60)})? Unsaved work in it is lost.", style = MaterialTheme.typography.bodyMedium, color = Hud.Ink) },
            confirmButton = {
                HudButton("End task", {
                    endTask = null
                    scope.launch { call("app.kill", jsonOf("pid" to w.pid, "confirm" to true, "force" to true)); delay(600); loadWindows() }
                }, danger = true)
            },
            dismissButton = { HudButton("Cancel", { endTask = null }) },
        )
    }
}
