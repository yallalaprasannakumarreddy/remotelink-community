package com.remotelink.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.remotelink.RL
import com.remotelink.permissions.PermissionCenter
import com.remotelink.security.Wire
import com.remotelink.session.LinkState
import com.remotelink.ui.components.HudButton
import com.remotelink.ui.components.HudPanel
import com.remotelink.ui.components.HudTopBar
import com.remotelink.ui.components.KeyValue
import com.remotelink.ui.theme.Hud

private fun uptime(s: Long) = "${s / 86400}d ${s % 86400 / 3600}h ${s % 3600 / 60}m"

@Composable
fun StatusScreen(onBack: () -> Unit) {
    val ctx = LocalContext.current
    val link by RL.link.state.collectAsStateWithLifecycle()
    val info by RL.link.host.collectAsStateWithLifecycle()
    val hs by RL.link.hostStatus.collectAsStateWithLifecycle()
    val rtt by RL.link.rttMs.collectAsStateWithLifecycle()
    val diagnostics by RL.link.diagnostics.collectAsStateWithLifecycle()
    val stats by RL.video.stats.collectAsStateWithLifecycle()
    val queued by RL.queue.size.collectAsStateWithLifecycle()
    val settings by RL.settings.flow.collectAsStateWithLifecycle()
    var tick by remember { mutableIntStateOf(0) }
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { tick++ }
    val perms = remember(tick, link) { PermissionCenter.list(ctx) }

    Column(Modifier.fillMaxSize().statusBarsPadding()) {
        HudTopBar("Device status", onBack)
        Column(Modifier.verticalScroll(rememberScrollState()).padding(12.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            HudPanel(title = "Laptop") {
                val i = info
                if (i == null) Text("No data yet - the laptop is offline.", color = Hud.Dim, style = MaterialTheme.typography.bodyMedium)
                else {
                    KeyValue("Name", i.name); KeyValue("System", i.os); KeyValue("Windows user", i.user); KeyValue("Agent version", i.version)
                    KeyValue("Remote control", if (i.paused) "PAUSED on laptop" else "enabled", if (i.paused) Hud.Amber else Hud.Green)
                }
                hs?.let { h ->
                    Text("CPU ${h.cpu.toInt()}%", style = MaterialTheme.typography.bodySmall, color = Hud.Dim)
                    LinearProgressIndicator(progress = { (h.cpu / 100).toFloat().coerceIn(0f, 1f) }, Modifier.fillMaxWidth(), color = Hud.Cyan, trackColor = Hud.Line)
                    Text("Memory ${h.mem.toInt()}%", style = MaterialTheme.typography.bodySmall, color = Hud.Dim)
                    LinearProgressIndicator(progress = { (h.mem / 100).toFloat().coerceIn(0f, 1f) }, Modifier.fillMaxWidth(), color = Hud.Cyan, trackColor = Hud.Line)
                    h.battery?.let { KeyValue("Battery", "$it%" + if (h.plugged) " (charging)" else "") }
                    KeyValue("Uptime", uptime(h.uptimeSec))
                    if (h.window.isNotBlank()) KeyValue("Active window", h.window.take(40))
                }
            }
            HudPanel(title = "Link") {
                KeyValue("Phone network", diagnostics.phoneInternet)
                KeyValue("Address discovery", diagnostics.addressDiscovery)
                KeyValue("Laptop reachability", diagnostics.laptopReachability)
                KeyValue("Sign-in", diagnostics.signIn)
                KeyValue("Failed attempts", diagnostics.failedAttempts.toString())
                diagnostics.retryInSeconds?.let { KeyValue("Retry in", "${it}s") }
                Text("A connection timeout cannot confirm whether the laptop is powered off.", color = Hud.Dim, style = MaterialTheme.typography.bodySmall)
                KeyValue("State", when (val l = link) { is LinkState.Online -> "online via ${l.path.lowercase()}"; is LinkState.Offline -> "offline (${l.reason})"; else -> link::class.simpleName.orEmpty().lowercase() })
                KeyValue("Round trip", rtt?.let { "$it ms" } ?: "-")
                if (RL.video.active) {
                    KeyValue("Screen transport", stats.transport.uppercase().ifBlank { "-" })
                    KeyValue("Frame rate", "${stats.fps} fps"); KeyValue("Bitrate", "${stats.kbps} kbit/s")
                    KeyValue("Packet loss", "${(stats.loss * 100).toInt()} %"); KeyValue("Quality level", "${stats.level} / 7")
                    stats.captureError?.let { KeyValue("Capture", it.take(40), Hud.Amber) }
                }
                KeyValue("Queued commands", queued.toString())
                KeyValue("Last path", settings.lastPath.ifBlank { "-" })
                RL.secure.pinnedSpki?.let { KeyValue("Laptop fingerprint", Wire.fingerprintShort(it)) }
                HudButton("Reconnect now", { RL.link.kick(); RL.link.start() }, Modifier.fillMaxWidth())
            }
            HudPanel(title = "This phone") {
                perms.forEach { KeyValue(it.title, if (it.granted) "granted" else "not granted", if (it.granted) Hud.Green else Hud.Amber) }
                KeyValue("Laptop may control phone", if (settings.allowLaptopControl) "yes" else "no", if (settings.allowLaptopControl) Hud.Ink else Hud.Amber)
            }
        }
    }
}
