package com.remotelink.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.remotelink.RL
import com.remotelink.permissions.PermissionCenter
import com.remotelink.session.HostUi
import com.remotelink.session.LinkService
import com.remotelink.session.LinkState
import com.remotelink.ui.LocalHost
import com.remotelink.ui.components.HudButton
import com.remotelink.ui.components.HostStateActions
import com.remotelink.ui.components.HudPanel
import com.remotelink.ui.components.PanelShape
import com.remotelink.ui.components.StatusPill
import com.remotelink.ui.components.toast
import com.remotelink.ui.theme.Hud
import com.remotelink.wake.WakeOnLan
import kotlinx.coroutines.launch

@Composable
fun HomeScreen(onNav: (String) -> Unit) {
    val ctx = LocalContext.current
    val host = LocalHost.current
    val scope = rememberCoroutineScope()
    val link by RL.link.state.collectAsStateWithLifecycle()
    val ui by RL.link.uiState.collectAsStateWithLifecycle()
    val info by RL.link.host.collectAsStateWithLifecycle()
    val hs by RL.link.hostStatus.collectAsStateWithLifecycle()
    val rtt by RL.link.rttMs.collectAsStateWithLifecycle()
    val settings by RL.settings.flow.collectAsStateWithLifecycle()
    val queued by RL.queue.size.collectAsStateWithLifecycle()
    var refresh by remember { mutableIntStateOf(0) }
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { refresh++ }
    val missing = remember(refresh, link) { PermissionCenter.list(ctx).filter { !it.granted && it.id in setOf("notifications", "battery") } }
    val streaming = RL.video.active

    LaunchedEffect(Unit) { if (PermissionCenter.list(ctx).first { it.id == "notifications" }.granted.not()) host.requestNotifications() }

    // "Online" is shown only when the Windows desktop can really be controlled; a locked/sleeping laptop says so.
    val (label, color) = when (link) {
        is LinkState.NeedsTrust -> "Confirm laptop" to Hud.Amber
        is LinkState.AuthFailed -> "Sign-in needed" to Hud.Red
        LinkState.Idle -> "Idle" to Hud.Dim
        else -> when (ui.ui) {
            HostUi.ONLINE -> (if (streaming) "Connected" else "Online") to (if (streaming) Hud.Green else Hud.Cyan)
            HostUi.CONNECTING, HostUi.RECONNECTING, HostUi.WAKING, HostUi.OFFLINE, HostUi.LOCKED -> ui.title to Hud.Amber
            HostUi.UNLOCKING -> ui.title to Hud.Cyan
            HostUi.UNLOCK_FAILED, HostUi.POWERED_OFF -> ui.title to Hud.Red
            HostUi.SLEEPING -> ui.title to Hud.Dim
        }
    }
    val online = ui.controllable

    Column(Modifier.fillMaxSize().statusBarsPadding().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("REMOTE", style = MaterialTheme.typography.titleLarge, color = Hud.Ink)
            Text("LINK", style = MaterialTheme.typography.titleLarge, color = Hud.Cyan)
        }

        HudPanel(title = "My laptop", accent = color.copy(alpha = 0.6f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(info?.name ?: settings.laptopName.ifBlank { "Laptop" }, style = MaterialTheme.typography.titleLarge, color = Hud.Ink, modifier = Modifier.weight(1f))
                StatusPill(label, color)
            }
            val sub = when (val l = link) {
                is LinkState.Online -> if (ui.controllable) "via ${l.path.lowercase()}" + (rtt?.let { " · $it ms" } ?: "") + (info?.os?.let { " · $it" } ?: "") else ui.detail
                is LinkState.Offline -> ui.detail.ifBlank { "${l.reason} · retry in ${l.retryInSec}s" }
                is LinkState.AuthFailed -> l.message
                else -> ui.detail
            }
            if (sub.isNotBlank()) Text(sub, style = MaterialTheme.typography.bodyMedium, color = Hud.Dim)
            if (online && hs != null) {
                val h = hs!!
                Text("CPU ${h.cpu.toInt()}%  ·  RAM ${h.mem.toInt()}%" + (h.battery?.let { "  ·  Battery $it%" + if (h.plugged) " ⚡" else "" } ?: ""),
                    style = MaterialTheme.typography.bodyMedium, color = Hud.Ink)
                if (h.window.isNotBlank()) Text("Active: ${h.window}", style = MaterialTheme.typography.bodySmall, color = Hud.Dim, maxLines = 1)
            }
            if (info?.paused == true && online) Text("Remote control is PAUSED on the laptop.", style = MaterialTheme.typography.bodyMedium, color = Hud.Amber)
            if (queued > 0) Text("$queued queued command(s) will apply when the laptop is back.", style = MaterialTheme.typography.bodySmall, color = Hud.Amber)
            Spacer(Modifier.height(2.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (online) HudButton("Open screen", { onNav("screen") }, Modifier.weight(1f), primary = true)
                else if (ui.ui == HostUi.LOCKED || ui.ui == HostUi.UNLOCK_FAILED || ui.ui == HostUi.UNLOCKING) {
                    // locked: UNLOCK LAPTOP (the app resumes control by itself once Windows reports the desktop unlocked)
                    HostStateActions(ui, Modifier.weight(1f))
                } else {
                    HudButton("Connect", { LinkService.start(ctx); RL.link.kick() }, Modifier.weight(1f), primary = true,
                        enabled = link !is LinkState.Connecting && link !is LinkState.AuthFailed)
                    HostStateActions(ui, Modifier.weight(1f))
                    if (ui.ui != HostUi.SLEEPING && ui.ui != HostUi.POWERED_OFF && !ui.canWake) {
                        HudButton("Wake laptop", { scope.launch { ctx.toast(RL.link.wakeLaptop().note) } }, Modifier.weight(1f))
                    }
                }
            }
        }

        if (missing.isNotEmpty()) {
            HudPanel(title = "Finish setup", accent = Hud.Amber.copy(alpha = 0.7f)) {
                Text("${missing.joinToString { it.title }} still needed for the best experience.", style = MaterialTheme.typography.bodyMedium, color = Hud.Ink)
                HudButton("Open permissions", { onNav("settings") }, Modifier.fillMaxWidth())
            }
        }

        val tiles = listOf(
            Triple("screen", "Remote screen", "See and tap the laptop"), Triple("touchpad", "Touchpad", "Mouse, scroll, gestures"),
            Triple("keyboard", "Keyboard", "Type on the laptop"), Triple("system", "System controls", "Volume, power, lock"),
            Triple("apps", "Applications", "Open, switch, close"), Triple("status", "Device status", "Link and laptop health"),
        )
        tiles.chunked(2).forEach { row ->
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                row.forEach { (route, title, sub) -> Tile(title, sub, Modifier.weight(1f)) { onNav(route) } }
            }
        }
        Tile("Settings", "Connection, streaming, permissions", Modifier.fillMaxWidth()) { onNav("settings") }
    }
}

@Composable
private fun Tile(title: String, sub: String, modifier: Modifier, onClick: () -> Unit) {
    Column(
        modifier.height(92.dp).clip(PanelShape).background(Hud.Panel).border(BorderStroke(1.dp, Hud.Line), PanelShape).clickable(onClick = onClick).padding(14.dp),
        verticalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(title.uppercase(), style = MaterialTheme.typography.titleMedium, color = Hud.Ink)
        Text(sub, style = MaterialTheme.typography.bodySmall, color = Hud.Dim)
    }
}
