package com.remotelink.ui.screens

import android.content.ClipData
import android.content.ClipboardManager
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.remotelink.RL
import com.remotelink.core.AppLog
import com.remotelink.permissions.PermState
import com.remotelink.permissions.PermissionCenter
import com.remotelink.phonecontrol.ScreenCaptureService
import com.remotelink.session.LinkService
import com.remotelink.session.Profiles
import com.remotelink.ui.LocalHost
import com.remotelink.ui.components.ChipRow
import com.remotelink.ui.components.HudButton
import com.remotelink.ui.components.HudPanel
import com.remotelink.ui.components.HudSlider
import com.remotelink.ui.components.HudTopBar
import com.remotelink.ui.components.StatusPill
import com.remotelink.ui.components.SwitchRow
import com.remotelink.ui.components.hudFieldColors
import com.remotelink.ui.components.toast
import com.remotelink.ui.theme.Hud

@Composable
fun SettingsScreen(onBack: () -> Unit, onSignedOut: () -> Unit) {
    val ctx = LocalContext.current
    val host = LocalHost.current
    val s by RL.settings.flow.collectAsStateWithLifecycle()
    val projection by RL.phoneScreen.projectionActive.collectAsStateWithLifecycle()
    var tick by remember { mutableIntStateOf(0) }
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { tick++ }
    val perms = remember(tick, projection) { PermissionCenter.list(ctx) }

    var addr by remember(s.host) { mutableStateOf(s.host) }
    var port by remember(s.port) { mutableStateOf(s.port.toString()) }
    var tunnel by remember(s.tunnelUrl) { mutableStateOf(s.tunnelUrl) }
    var macs by remember(s.wakeMacs) { mutableStateOf(s.wakeMacs.joinToString(", ")) }
    var wakeHost by remember(s.wakeHost) { mutableStateOf(s.wakeHost) }
    var wakePort by remember(s.wakePort) { mutableStateOf(s.wakePort.toString()) }
    var confirmForget by remember { mutableStateOf(false) }
    var showAppInfoHint by remember { mutableStateOf(false) }
    var showWebRtcLicenses by remember { mutableStateOf(false) }
    var showAndroidRuntimeLicenses by remember { mutableStateOf(false) }

    Column(Modifier.fillMaxSize().statusBarsPadding()) {
        HudTopBar("Settings", onBack)
        Column(Modifier.verticalScroll(rememberScrollState()).padding(12.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {

            HudPanel(title = "Connection") {
                OutlinedTextField(addr, { addr = it.trim() }, Modifier.fillMaxWidth(), label = { Text("Laptop address") }, singleLine = true, colors = hudFieldColors(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(port, { port = it.filter(Char::isDigit) }, Modifier.weight(0.4f), label = { Text("Port") }, singleLine = true, colors = hudFieldColors(),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
                    OutlinedTextField(tunnel, { tunnel = it.trim() }, Modifier.weight(1f), label = { Text("Tunnel override (debug)") }, singleLine = true, colors = hudFieldColors(),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
                }
                Text("The app tries the home-network address, the internet address and the laptop's current Cloudflare tunnel at the same time and keeps the fastest. The tunnel address is discovered and refreshed automatically (signed, expiring records); fill the override field only for debugging.", style = MaterialTheme.typography.bodySmall, color = Hud.Dim)
                HudButton("Save and reconnect", {
                    val p = port.toIntOrNull()
                    if (p == null || p !in 1024..65535) ctx.toast("Port must be 1024-65535") else {
                        val h = Profiles.hostOnly(addr)
                        RL.settings.update { it.copy(host = h, port = p, tunnelUrl = tunnel, duckdns = if (h.endsWith(".duckdns.org")) h.removeSuffix(".duckdns.org") else "") }
                        RL.link.stop(); RL.link.start(); ctx.toast("Saved")
                    }
                }, Modifier.fillMaxWidth(), primary = true)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    HudButton("Sign out", { RL.link.signOut(); LinkService.stop(ctx); onSignedOut() }, Modifier.weight(1f))
                    HudButton("Forget laptop", { confirmForget = true }, Modifier.weight(1f), danger = true)
                }
            }

            HudPanel(title = "Screen streaming") {
                Text("Quality preset", style = MaterialTheme.typography.bodyMedium, color = Hud.Dim)
                ChipRow(listOf("auto" to "Auto", "high" to "High", "balanced" to "Bal.", "low_latency" to "Fast", "data_saver" to "Saver"), s.preset) { p -> RL.video.setPreset(p) }
                Text("Auto adapts resolution, frame rate and quality to the connection. High and Balanced favour sharpness; Fast favours latency; Saver minimises data.",
                    style = MaterialTheme.typography.bodySmall, color = Hud.Dim)
                HudSlider("Max frame rate", s.maxFps.toFloat(), { v -> RL.settings.update { it.copy(maxFps = v.toInt()) } }, 5f..60f, { "${it.toInt()} fps" })
                Text("Video transport", style = MaterialTheme.typography.bodyMedium, color = Hud.Dim)
                ChipRow(listOf("auto" to "Auto", "webrtc" to "WebRTC", "ws" to "WSS only"), s.videoMode) { m -> RL.settings.update { it.copy(videoMode = m) } }
                Text("Auto tries low-latency WebRTC and falls back to the always-working WSS stream. Applies at the next screen start.", style = MaterialTheme.typography.bodySmall, color = Hud.Dim)
            }

            HudPanel(title = "Touchpad & keyboard") {
                HudSlider("Pointer speed", s.padSpeed, { v -> RL.settings.update { it.copy(padSpeed = v) } }, 0.5f..3f, { "%.1fx".format(it) })
                HudSlider("Scroll speed", s.scrollSpeed, { v -> RL.settings.update { it.copy(scrollSpeed = v) } }, 0.3f..3f, { "%.1fx".format(it) })
                SwitchRow("Natural scrolling", "Content follows your fingers", s.naturalScroll) { v -> RL.settings.update { it.copy(naturalScroll = v) } }
                SwitchRow("Tap to click", "Tap = click, two-finger tap = right click", s.tapToClick) { v -> RL.settings.update { it.copy(tapToClick = v) } }
            }

            HudPanel(title = "Laptop controls this phone") {
                SwitchRow("Allow laptop to control this phone", "Master switch. Off = the laptop can do nothing here.", s.allowLaptopControl) { v -> RL.settings.update { it.copy(allowLaptopControl = v) } }
                SwitchRow("View my screen", null, s.allowView, s.allowLaptopControl) { v -> RL.settings.update { it.copy(allowView = v) } }
                Text("Phone taps and typing are unavailable in this version. No accessibility service is installed, to avoid the payment-app warning.", style = MaterialTheme.typography.bodySmall, color = Hud.Dim)
                SwitchRow("See and dismiss notifications", null, s.allowNotifications, s.allowLaptopControl) { v -> RL.settings.update { it.copy(allowNotifications = v) } }
                SwitchRow("Open apps, volume, brightness", null, s.allowDevice, s.allowLaptopControl) { v -> RL.settings.update { it.copy(allowDevice = v) } }
                SwitchRow("Start the link after reboot", "So the laptop can reach the phone without opening the app", s.autostart) { v -> RL.settings.update { it.copy(autostart = v) } }
            }

            HudPanel(title = "Wake-on-LAN") {
                OutlinedTextField(macs, { macs = it }, Modifier.fillMaxWidth(), label = { Text("Laptop MAC address(es)") }, colors = hudFieldColors(), minLines = 1, maxLines = 3)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(wakeHost, { wakeHost = it.trim() }, Modifier.weight(1f), label = { Text("Remote wake address (optional)") }, singleLine = true, colors = hudFieldColors())
                    OutlinedTextField(wakePort, { wakePort = it.filter(Char::isDigit) }, Modifier.weight(0.5f), label = { Text("UDP port") }, singleLine = true, colors = hudFieldColors(),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
                }
                Text("MAC addresses are learned automatically while connected. Waking from the internet needs your router to forward that UDP port to the laptop; at home the phone broadcasts on the LAN. See docs/NETWORKING.md.",
                    style = MaterialTheme.typography.bodySmall, color = Hud.Dim)
                HudButton("Save", {
                    RL.settings.update { it.copy(wakeMacs = macs.split(",", " ", ";").map(String::trim).filter(String::isNotBlank), wakeHost = wakeHost, wakePort = wakePort.toIntOrNull() ?: 9) }
                    ctx.toast("Saved")
                }, Modifier.fillMaxWidth())
            }

            HudPanel(title = "Permissions") {
                Text("Nothing is enabled silently. Each permission is explained here and granted in Android's own settings.", style = MaterialTheme.typography.bodySmall, color = Hud.Dim)
                perms.forEach { p -> PermissionRow(p, onGrant = {
                    when (p.id) {
                        "notifications" -> host.requestNotifications()
                        "projection" -> host.requestProjection()
                        else -> PermissionCenter.intent(ctx, p.id)?.let { host.open(it) }
                    }
                }, onRestricted = { showAppInfoHint = true }) }
                if (projection) HudButton("Stop screen capture", { ScreenCaptureService.stop(ctx) }, Modifier.fillMaxWidth())
            }

            HudPanel(title = "Diagnostics") {
                HudButton("Copy log to clipboard", {
                    ctx.getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("RemoteLink log", AppLog.dump()))
                    ctx.toast("Log copied (contains no passwords or tokens)")
                }, Modifier.fillMaxWidth())
                Text("RemoteLink 1.1.6", style = MaterialTheme.typography.bodySmall, color = Hud.Dim)
                HudButton("Android runtime licenses and notices", { showAndroidRuntimeLicenses = true }, Modifier.fillMaxWidth())
                HudButton("WebRTC third-party notices", { showWebRtcLicenses = true }, Modifier.fillMaxWidth())
            }
        }
    }

    if (confirmForget) AlertDialog(
        onDismissRequest = { confirmForget = false }, containerColor = Hud.Panel,
        title = { Text("FORGET THIS LAPTOP?", style = MaterialTheme.typography.titleMedium, color = Hud.Red) },
        text = { Text("Removes the trusted laptop identity and your session. Use this when you reinstalled the laptop agent or want to pair a different laptop.", style = MaterialTheme.typography.bodyMedium, color = Hud.Ink) },
        confirmButton = { HudButton("Forget", { confirmForget = false; RL.link.forgetLaptop(); LinkService.stop(ctx); onSignedOut() }, danger = true) },
        dismissButton = { HudButton("Cancel", { confirmForget = false }) },
    )
    if (showAppInfoHint) AlertDialog(
        onDismissRequest = { showAppInfoHint = false }, containerColor = Hud.Panel,
        title = { Text("SWITCH IS GREYED OUT?", style = MaterialTheme.typography.titleMedium, color = Hud.Cyan) },
        text = { Text("Android blocks notification access for apps installed from an APK file until you allow it once:\n\nApp info → ⋮ (top right) → Allow restricted settings. Then come back and try again.", style = MaterialTheme.typography.bodyMedium, color = Hud.Ink) },
        confirmButton = { HudButton("Open app info", { showAppInfoHint = false; PermissionCenter.intent(ctx, "app_info")?.let { host.open(it) } }, primary = true) },
        dismissButton = { HudButton("Close", { showAppInfoHint = false }) },
    )
    if (showWebRtcLicenses) {
        val notices = remember {
            runCatching { ctx.assets.open("licenses/WEBRTC-v150.7871.10.md").bufferedReader().use { it.readText() } }
                .getOrElse { "Unable to load the bundled WebRTC notice file." }
        }
        AlertDialog(
            onDismissRequest = { showWebRtcLicenses = false },
            containerColor = Hud.Panel,
            title = { Text("WEBRTC THIRD-PARTY NOTICES", style = MaterialTheme.typography.titleMedium, color = Hud.Cyan) },
            text = {
                Text(
                    notices,
                    modifier = Modifier.heightIn(max = 520.dp).verticalScroll(rememberScrollState()),
                    style = MaterialTheme.typography.bodySmall,
                    color = Hud.Ink,
                )
            },
            confirmButton = { HudButton("Close", { showWebRtcLicenses = false }, primary = true) },
        )
    }
    if (showAndroidRuntimeLicenses) {
        val notices = remember {
            runCatching { ctx.assets.open("licenses/ANDROID_RUNTIME_NOTICES.md").bufferedReader().use { it.readText() } }
                .getOrElse { "Unable to load the bundled Android runtime notice file." }
        }
        AlertDialog(
            onDismissRequest = { showAndroidRuntimeLicenses = false },
            containerColor = Hud.Panel,
            title = { Text("ANDROID RUNTIME LICENSES", style = MaterialTheme.typography.titleMedium, color = Hud.Cyan) },
            text = {
                Text(
                    notices,
                    modifier = Modifier.heightIn(max = 520.dp).verticalScroll(rememberScrollState()),
                    style = MaterialTheme.typography.bodySmall,
                    color = Hud.Ink,
                )
            },
            confirmButton = { HudButton("Close", { showAndroidRuntimeLicenses = false }, primary = true) },
        )
    }
}

@Composable
private fun PermissionRow(p: PermState, onGrant: () -> Unit, onRestricted: () -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp), modifier = Modifier.padding(top = 6.dp)) {
        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Text(p.title, style = MaterialTheme.typography.titleMedium, color = Hud.Ink, modifier = Modifier.weight(1f))
            StatusPill(if (p.granted) "On" else "Off", if (p.granted) Hud.Green else Hud.Amber)
        }
        Text(p.why, style = MaterialTheme.typography.bodySmall, color = Hud.Dim)
        Text("Enables: ${p.enables}", style = MaterialTheme.typography.labelSmall, color = Hud.Cyan)
        if (!p.granted) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            HudButton("Grant", onGrant, Modifier.weight(1f), primary = true)
            if (p.needsRestrictedUnlock) HudButton("Greyed out?", onRestricted, Modifier.weight(1f))
        }
    }
}

