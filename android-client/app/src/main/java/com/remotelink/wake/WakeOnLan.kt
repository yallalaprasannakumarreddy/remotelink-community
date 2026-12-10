package com.remotelink.wake

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import com.remotelink.core.AppLog
import com.remotelink.settings.AppSettings
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Sends Wake-on-LAN magic packets. Honest limits (see docs/NETWORKING.md): a magic packet only reaches a sleeping PC
 *  - from this phone while on the SAME network (LAN broadcast), or
 *  - from anywhere if your router forwards a UDP port to the PC / supports its own wake feature (unicast to the
 *    "wake host:port" configured in Settings).
 * Whether the laptop actually wakes also depends on its BIOS, network adapter and sleep type.
 */
object WakeOnLan {
    data class Result(val packets: Int, val onWifi: Boolean, val note: String)

    fun magicPacket(mac: String): ByteArray {
        val hex = mac.replace("-", ":").split(":")
        require(hex.size == 6) { "bad MAC: $mac" }
        val m = ByteArray(6) { hex[it].toInt(16).toByte() }
        return ByteArray(6) { 0xFF.toByte() } + ByteArray(16 * 6) { m[it % 6] }
    }

    suspend fun send(ctx: Context, s: AppSettings): Result = withContext(Dispatchers.IO) {
        val macs = s.wakeMacs.filter { Regex("^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$").matches(it) }
        if (macs.isEmpty()) return@withContext Result(0, false, "No laptop MAC address known yet. Connect once while the laptop is on, or enter it in Settings.")
        val cm = ctx.getSystemService(ConnectivityManager::class.java)
        val wifi = cm.allNetworks.firstOrNull { cm.getNetworkCapabilities(it)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true }
        val targets = mutableListOf<Pair<String, Int>>()
        if (wifi != null) for (b in listOf("255.255.255.255") + s.lanBroadcasts) for (p in listOf(9, 7)) targets += b to p
        val remote = s.wakeHost.ifBlank { "" }
        if (remote.isNotBlank()) targets += remote to s.wakePort
        var sent = 0
        for ((host, port) in targets.distinct()) {
            val addr = try { InetAddress.getByName(host) } catch (e: Exception) { AppLog.w("WoL: cannot resolve $host"); continue }
            try {
                DatagramSocket().use { sock ->
                    sock.broadcast = true
                    if (wifi != null && host != remote) wifi.bindSocket(sock) // send LAN broadcasts through Wi-Fi even if mobile data is the default route
                    for (mac in macs) { val pkt = magicPacket(mac); sock.send(DatagramPacket(pkt, pkt.size, addr, port)); sent++ }
                }
            } catch (e: Exception) { AppLog.w("WoL to $host:$port failed", e) }
        }
        val note = when {
            sent == 0 -> "Could not send any packet."
            wifi == null && remote.isBlank() -> "Not on Wi-Fi and no remote wake address is set: the packet cannot reach the laptop's network."
            wifi == null -> "Sent to your router/remote address only. It works only if the router forwards UDP to the laptop."
            else -> "Magic packets sent. If the laptop does not wake, see 'Wake-on-LAN' in the troubleshooting guide."
        }
        Result(sent, wifi != null, note)
    }
}
