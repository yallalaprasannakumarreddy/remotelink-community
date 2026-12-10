package com.remotelink.session

/** What the laptop says about itself while a secure session is open (the service's HostState, see service/state.py). */
data class HostPhase(
    val state: String = "ready", val detail: String = "", val canControl: Boolean = true, val canUnlock: Boolean = false,
    val unlockConfigured: Boolean = true,
) {
    companion object {
        /** A laptop that predates the service reports nothing: it is the desktop agent itself, i.e. controllable. */
        val LEGACY = HostPhase()
    }
}

/** The ten states the phone distinguishes. "ONLINE" is only ever shown when the Windows desktop can be controlled right now. */
enum class HostUi { CONNECTING, ONLINE, OFFLINE, LOCKED, UNLOCKING, UNLOCK_FAILED, SLEEPING, WAKING, POWERED_OFF, RECONNECTING }

data class HostUiState(
    val ui: HostUi, val title: String, val detail: String = "", val canUnlock: Boolean = false, val canWake: Boolean = false,
    /** True only for ONLINE: mouse, keyboard, screen and application control are available. */
    val controllable: Boolean = false,
)

/** What the link layer currently knows (kept free of Android types so the decision logic is unit-testable). */
data class LinkFacts(
    val connected: Boolean,             // secure session open and authenticated
    val connecting: Boolean,            // an attempt is running
    val everConnected: Boolean,         // this phone has reached the laptop before
    val failedAttempts: Int,            // consecutive failed attempts since the last session
    val phoneHasInternet: Boolean,
    val phase: HostPhase?,              // live phase while connected
    val lastAnnounced: String?,         // "sleeping" | "shutting_down" | "restarting" announced just before the link dropped
    val wakeSentAtMs: Long?,            // when the user last pressed WAKE LAPTOP
    val nowMs: Long,
    val canWake: Boolean,               // a MAC address is known
)

object HostUiLogic {
    const val WAKE_WINDOW_MS = 120_000L

    fun derive(f: LinkFacts): HostUiState {
        val wakeWindow = f.wakeSentAtMs?.let { f.nowMs - it in 0..WAKE_WINDOW_MS } == true
        if (f.connected) {
            val p = f.phase ?: HostPhase.LEGACY
            return when (p.state) {
                "ready" -> if (p.canControl) HostUiState(HostUi.ONLINE, "Online", controllable = true)
                           else HostUiState(HostUi.RECONNECTING, "Starting", "Windows is unlocked; RemoteLink is starting its desktop agent")
                "starting" -> HostUiState(HostUi.RECONNECTING, "Starting", "Windows is unlocked; RemoteLink is starting its desktop agent")
                "locked" -> HostUiState(HostUi.LOCKED, "Laptop locked", lockedDetail(p), canUnlock = p.canUnlock)
                "signed_out" -> HostUiState(HostUi.LOCKED, "Laptop at sign-in screen", lockedDetail(p), canUnlock = p.canUnlock)
                "unlocking" -> HostUiState(HostUi.UNLOCKING, "Unlocking", "Windows is verifying the sign-in")
                "unlock_failed" -> HostUiState(HostUi.UNLOCK_FAILED, "Unlock failed", p.detail.ifBlank { "Windows did not accept the unlock" }, canUnlock = p.canUnlock)
                "sleeping" -> HostUiState(HostUi.SLEEPING, "Laptop sleeping", canWake = f.canWake)
                "shutting_down" -> HostUiState(HostUi.POWERED_OFF, "Laptop shutting down", "It will be powered off", canWake = f.canWake)
                "restarting" -> HostUiState(HostUi.RECONNECTING, "Laptop restarting", "RemoteLink reconnects by itself when Windows is back")
                else -> HostUiState(HostUi.CONNECTING, "Connecting", p.state)
            }
        }
        // ---- no session ----
        if (!f.phoneHasInternet) return HostUiState(HostUi.OFFLINE, "Offline", "This phone has no internet connection. RemoteLink reconnects automatically when it returns.")
        if (wakeWindow) return HostUiState(HostUi.WAKING, "Waking laptop", "Magic packet sent - waiting for Windows and RemoteLink to come up", canWake = false)
        val woke = f.wakeSentAtMs != null  // a wake was tried and the window ran out
        return when (f.lastAnnounced) {
            "sleeping" -> if (woke) HostUiState(HostUi.POWERED_OFF, "Laptop did not wake",
                "It stayed asleep or off. Wake-on-LAN may be unsupported (Modern Standby) or the laptop is on another network.", canWake = f.canWake)
            else HostUiState(HostUi.SLEEPING, "Laptop sleeping", canWake = f.canWake)
            "shutting_down" -> HostUiState(HostUi.POWERED_OFF, "Laptop powered off",
                if (woke) "It did not answer the wake request: this hardware may not support network wake." else "Press the power button on the laptop (or try WAKE).", canWake = f.canWake)
            "restarting" -> if (f.failedAttempts < 6) HostUiState(HostUi.RECONNECTING, "Laptop restarting", "RemoteLink reconnects by itself when Windows is back")
            else HostUiState(HostUi.POWERED_OFF, "Laptop not coming back", "It did not return after the restart. Check it at the laptop.", canWake = f.canWake)
            else -> when {
                f.connecting && f.everConnected -> HostUiState(HostUi.RECONNECTING, "Reconnecting")
                f.connecting -> HostUiState(HostUi.CONNECTING, "Connecting")
                f.failedAttempts >= 3 && woke -> HostUiState(HostUi.POWERED_OFF, "Laptop unreachable",
                    "No answer after the wake request: it is off, asleep without Wake-on-LAN, or on another network.", canWake = f.canWake)
                f.failedAttempts >= 3 -> HostUiState(HostUi.OFFLINE, "Laptop unreachable",
                    "Not reachable. It may be asleep or off - you can try WAKE LAPTOP. RemoteLink keeps retrying.", canWake = f.canWake)
                f.everConnected -> HostUiState(HostUi.RECONNECTING, "Reconnecting")
                else -> HostUiState(HostUi.CONNECTING, "Connecting")
            }
        }
    }

    private fun lockedDetail(p: HostPhase): String = when {
        p.canUnlock -> "Press UNLOCK LAPTOP - Windows will verify the sign-in itself"
        !p.unlockConfigured -> "Remote unlock is not set up. Open RemoteLink on the laptop -> Unlock tab."
        else -> "Remote unlock is unavailable right now"
    }
}
