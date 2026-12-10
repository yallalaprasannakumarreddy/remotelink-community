package com.remotelink.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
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
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.remotelink.RL
import com.remotelink.security.Wire
import com.remotelink.session.LinkService
import com.remotelink.session.LinkState
import com.remotelink.session.Profiles
import com.remotelink.ui.components.HudButton
import com.remotelink.ui.components.hudFieldColors
import com.remotelink.ui.theme.Hud

@Composable
fun LoginScreen(onSignedIn: () -> Unit) {
    val ctx = LocalContext.current
    val saved = RL.settings.value
    val state by RL.link.state.collectAsStateWithLifecycle()
    val diagnostics by RL.link.diagnostics.collectAsStateWithLifecycle()
    var addr by remember { mutableStateOf(saved.host) }
    var port by remember { mutableStateOf(saved.port.toString()) }
    var tunnel by remember { mutableStateOf(saved.tunnelUrl) }
    var user by remember { mutableStateOf(saved.username) }
    var pass by remember { mutableStateOf("") }
    var advanced by remember { mutableStateOf(saved.tunnelUrl.isNotBlank() || saved.port != 8443) }
    var localError by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(state) { if (state is LinkState.Online) { pass = ""; onSignedIn() } }

    val busy = state is LinkState.Connecting || state is LinkState.NeedsTrust
    Column(
        Modifier.fillMaxSize().statusBarsPadding().verticalScroll(rememberScrollState()).padding(22.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Spacer(Modifier.height(24.dp))
        Text("REMOTE", style = MaterialTheme.typography.headlineMedium, color = Hud.Ink)
        Text("LINK", style = MaterialTheme.typography.headlineMedium, color = Hud.Cyan)
        Text("Private control link between this phone and your laptop. Sign in with the account you created in the RemoteLink window on the laptop.",
            style = MaterialTheme.typography.bodyMedium, color = Hud.Dim)
        Spacer(Modifier.height(6.dp))

        OutlinedTextField(addr, { addr = it.trim() }, Modifier.fillMaxWidth(), label = { Text("Laptop address (e.g. mylaptop.duckdns.org)") },
            singleLine = true, colors = hudFieldColors(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
        OutlinedTextField(user, { user = it }, Modifier.fillMaxWidth(), label = { Text("Username") }, singleLine = true, colors = hudFieldColors(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Ascii))
        OutlinedTextField(pass, { pass = it }, Modifier.fillMaxWidth(), label = { Text("Password") }, singleLine = true, colors = hudFieldColors(),
            visualTransformation = PasswordVisualTransformation(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password))
        if (advanced) {
            OutlinedTextField(port, { port = it.filter(Char::isDigit) }, Modifier.fillMaxWidth(), label = { Text("Port (default 8443)") }, singleLine = true,
                colors = hudFieldColors(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
            OutlinedTextField(tunnel, { tunnel = it.trim() }, Modifier.fillMaxWidth(), label = { Text("Debug override: tunnel address (normally found automatically)") }, singleLine = true,
                colors = hudFieldColors(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
        } else {
            HudButton("Advanced (port, debug tunnel override)", { advanced = true }, Modifier.fillMaxWidth())
        }

        val err = localError ?: (state as? LinkState.AuthFailed)?.message ?: (state as? LinkState.Offline)?.let { "${it.reason} - retrying…" }
        if (err != null) Text(err, style = MaterialTheme.typography.bodyMedium, color = if (state is LinkState.Offline) Hud.Amber else Hud.Red)
        if (state is LinkState.Connecting) Text("Connecting to your laptop…", style = MaterialTheme.typography.bodyMedium, color = Hud.Cyan)
        Text("Phone: ${diagnostics.phoneInternet} · Address: ${diagnostics.addressDiscovery}", style = MaterialTheme.typography.bodySmall, color = Hud.Dim)
        Text("Laptop: ${diagnostics.laptopReachability} · Sign-in: ${diagnostics.signIn}", style = MaterialTheme.typography.bodySmall, color = Hud.Dim)

        HudButton(if (busy) "Connecting…" else "Connect", {
            localError = null
            val p = port.toIntOrNull()
            when {
                addr.isBlank() && tunnel.isBlank() -> localError = "Enter your laptop's address"
                user.isBlank() || pass.isEmpty() -> localError = "Enter username and password"
                p == null || p !in 1024..65535 -> localError = "Port must be 1024-65535"
                !Profiles.isValidTunnelAddress(tunnel) -> localError = "Tunnel override must be a hostname or URL"
                else -> {
                    RL.link.signIn(addr, p, tunnel, user, pass)
                    LinkService.start(ctx)
                }
            }
        }, Modifier.fillMaxWidth(), primary = true, enabled = !busy)
    }

    val trust = state as? LinkState.NeedsTrust
    if (trust != null) {
        val groups = trust.fingerprint.split(" ")
        AlertDialog(
            onDismissRequest = {},
            containerColor = Hud.Panel,
            title = { Text("IS THIS YOUR LAPTOP?", style = MaterialTheme.typography.titleMedium, color = Hud.Cyan) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text("Open RemoteLink on the laptop (Status tab) and compare the 'Security fingerprint'. The first four groups below must be identical. Only continue if they are.",
                        style = MaterialTheme.typography.bodyMedium, color = Hud.Ink)
                    Text(groups.take(4).joinToString(" "), style = MaterialTheme.typography.titleLarge, color = Hud.Cyan, fontFamily = FontFamily.Monospace)
                    Text(groups.drop(4).chunked(4).joinToString("\n") { it.joinToString(" ") }, style = MaterialTheme.typography.bodySmall, color = Hud.Dim, fontFamily = FontFamily.Monospace)
                }
            },
            confirmButton = { HudButton("They match - trust", { RL.link.confirmTrust(true) }, primary = true) },
            dismissButton = { HudButton("Cancel", { RL.link.confirmTrust(false) }) },
        )
    }
}
