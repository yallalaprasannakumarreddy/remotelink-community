package com.remotelink.session

import com.remotelink.core.AppLog
import com.remotelink.security.Tls
import com.remotelink.settings.AppSettings
import java.net.URI
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request

/** One way of reaching the laptop. pinnedTls = the laptop's own self-signed certificate (verified by key pin). */
data class Profile(val name: String, val url: String, val pinnedTls: Boolean)

object Profiles {
    fun hostOnly(h: String): String = h.trim().removePrefix("https://").removePrefix("wss://").substringBefore("/").substringBefore(":")

    /** Empty is allowed because a tunnel override is optional; non-empty values must be valid URL authorities. */
    fun isValidTunnelAddress(input: String): Boolean {
        val raw = input.trim()
        if (raw.isEmpty()) return true
        val candidate = if (raw.contains("://")) raw else "https://$raw"
        val uri = try { URI(candidate) } catch (_: Exception) { return false }
        if (uri.scheme?.lowercase() !in setOf("http", "https", "ws", "wss")) return false
        if (uri.host.isNullOrBlank() || uri.rawUserInfo != null || uri.rawQuery != null || uri.rawFragment != null) return false
        if (uri.port != -1 && uri.port !in 1..65535) return false
        return uri.rawPath.isNullOrEmpty() || uri.rawPath == "/"
    }

    fun tunnelWs(u: String): String {
        require(isValidTunnelAddress(u) && u.isNotBlank()) { "Tunnel override must be a hostname or URL" }
        val candidate = if (u.trim().contains("://")) u.trim() else "https://${u.trim()}"
        val uri = URI(candidate)
        return "wss://${uri.rawAuthority}/ws"
    }

    /** Fast LAN path first (no NAT hairpin needed at home), then the internet address, then the tunnel. */
    fun build(s: AppSettings, onWifi: Boolean, tunnelCache: String?, paired: Boolean = false): List<Profile> {
        val out = mutableListOf<Profile>()
        if (onWifi) s.lanIps.distinct().take(16).forEach { out += Profile("LAN", "wss://$it:${s.port}/ws", true) }
        if (s.host.isNotBlank()) out += Profile("DIRECT", "wss://${hostOnly(s.host)}:${s.port}/ws", true)
        val tunnel = s.tunnelUrl.ifBlank { tunnelCache.orEmpty() }
        if (tunnel.isNotBlank() && isValidTunnelAddress(tunnel)) out += Profile("TUNNEL", tunnelWs(tunnel), false)
        if (paired && s.lastWorkingTunnel.startsWith("wss://")) {
            val currentTunnel = out.lastOrNull()?.takeIf { it.name == "TUNNEL" }?.url
            if (s.lastWorkingTunnel != currentTunnel) out += Profile("TUNNEL SAVED", s.lastWorkingTunnel, false)
        }
        return out
    }
}

/**
 * Finds the laptop's CURRENT reachable endpoint with no manual step. The laptop signs a short-lived record with its
 * identity key and publishes it on two free, independent channels; we read both at once and keep the newest record
 * that verifies:
 *   1. the DuckDNS TXT record, over DNS-over-HTTPS (host names AND IP literals, so a network that blocks one resolver
 *      name does not blind us; certificates are verified normally)
 *   2. an ntfy.sh topic derived from the pinned identity key (works even if DuckDNS is blocked/unreachable)
 * A record is only a hint about where to try - the end-to-end handshake still decides who we are talking to.
 */
class EndpointResolver(private val http: OkHttpClient = Tls.plainClient()) {
    private val client = http.newBuilder().callTimeout(7, java.util.concurrent.TimeUnit.SECONDS).build()

    private suspend fun fetch(url: String, accept: String? = null): List<String> = try {
        val req = Request.Builder().url(url).apply { if (accept != null) header("accept", accept) }.build()
        client.newCall(req).execute().use { r -> if (r.isSuccessful) EndpointRecord.extract(r.body?.string().orEmpty()) else emptyList() }
    } catch (e: Exception) {
        AppLog.d("endpoint lookup via ${url.substringAfter("//").substringBefore("/")} failed: ${e.message}")
        emptyList()
    }

    /** [spki] = the pinned laptop key (null before the first pairing: records are then only syntax-checked). */
    suspend fun resolve(duckdnsSub: String, spki: ByteArray?, newestSeen: Long): Endpoint? = withContext(Dispatchers.IO) {
        val sources = mutableListOf<String>()
        if (duckdnsSub.isNotBlank()) {
            val name = "$duckdnsSub.duckdns.org"
            sources += "https://cloudflare-dns.com/dns-query?name=$name&type=TXT"
            sources += "https://dns.google/resolve?name=$name&type=TXT"
            sources += "https://1.1.1.1/dns-query?name=$name&type=TXT"
            sources += "https://8.8.8.8/resolve?name=$name&type=TXT"
        }
        if (spki != null) sources += "https://ntfy.sh/${EndpointRecord.ntfyTopic(spki)}/json?poll=1&since=2h"
        if (sources.isEmpty()) return@withContext null
        val found = coroutineScope { sources.map { u -> async { fetch(u, if (u.contains("ntfy.sh")) null else "application/dns-json") } }.awaitAll() }.flatten()
        EndpointRecord.pickNewest(found, spki, System.currentTimeMillis() / 1000, newestSeen)
    }
}
