package com.remotelink.session

/** Read-only connection facts for troubleshooting. A timeout alone never means the laptop is powered off. */
data class ConnectionDiagnostics(
    val phoneInternet: String,
    val addressDiscovery: String,
    val laptopReachability: String,
    val signIn: String,
    val failedAttempts: Int,
    val retryInSeconds: Int?,
)
