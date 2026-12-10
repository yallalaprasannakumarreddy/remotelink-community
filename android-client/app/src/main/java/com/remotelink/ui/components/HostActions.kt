package com.remotelink.ui.components

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.remotelink.RL
import com.remotelink.session.HostUi
import com.remotelink.session.HostUiState
import com.remotelink.session.LinkException
import kotlinx.coroutines.launch

/**
 * The two actions that make sense when the Windows desktop cannot be controlled right now:
 *   UNLOCK LAPTOP - asks Windows (through its own credential provider) to unlock; the app resumes by itself afterwards
 *   WAKE LAPTOP   - Wake-on-LAN, honest about what the hardware/network allows
 * Shown by the My Laptop card and by every screen that needs the desktop.
 */
@Composable
fun HostStateActions(ui: HostUiState, modifier: Modifier = Modifier) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    val showWake = ui.canWake || ui.ui == HostUi.SLEEPING || ui.ui == HostUi.POWERED_OFF
    val showUnlock = ui.ui == HostUi.LOCKED || ui.ui == HostUi.UNLOCK_FAILED
    if (!showWake && !showUnlock) return
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (showUnlock) {
            HudButton(
                if (busy) "Unlocking…" else if (ui.ui == HostUi.UNLOCK_FAILED) "TRY UNLOCK AGAIN" else "UNLOCK LAPTOP",
                {
                    busy = true
                    scope.launch {
                        try {
                            RL.link.unlockLaptop() // the UI then follows the laptop's own state: Unlocking -> Online (or Unlock failed)
                        } catch (e: LinkException) {
                            ctx.toast(e.message ?: "Unlock failed")
                        } finally { busy = false }
                    }
                },
                Modifier.fillMaxWidth(), primary = true, enabled = ui.canUnlock && !busy,
            )
        }
        if (showWake) {
            HudButton("WAKE LAPTOP", { scope.launch { ctx.toast(RL.link.wakeLaptop().note) } }, Modifier.fillMaxWidth(), primary = !showUnlock)
        }
    }
}
