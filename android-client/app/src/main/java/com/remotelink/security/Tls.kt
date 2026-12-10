package com.remotelink.security

import com.remotelink.session.Profile
import java.net.InetAddress
import java.net.Socket
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.concurrent.TimeUnit
import javax.net.SocketFactory
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager
import okhttp3.OkHttpClient

/** TLS for the laptop's self-signed certificate: only a certificate whose public key matches the pin is accepted. */
class PinnedTrustManager(private val pinnedSpki: ByteArray) : X509TrustManager {
    private val pin = Wire.sha256(pinnedSpki)
    override fun checkClientTrusted(chain: Array<X509Certificate>?, authType: String?) =
        throw CertificateException("client certificates are not supported")

    override fun checkServerTrusted(chain: Array<X509Certificate>?, authType: String?) {
        val leaf = chain?.firstOrNull() ?: throw CertificateException("empty certificate chain")
        if (!MessageDigest.isEqual(Wire.sha256(leaf.publicKey.encoded), pin)) throw CertificateException("pinned key mismatch")
    }

    override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
}

/**
 * Used ONLY for the very first pairing handshake when there is nothing to pin yet. No credentials are sent on
 * that connection: the app first shows the laptop's fingerprint and waits for the user to confirm it.
 */
object PairingTrustManager : X509TrustManager {
    override fun checkClientTrusted(chain: Array<X509Certificate>?, authType: String?) = Unit
    override fun checkServerTrusted(chain: Array<X509Certificate>?, authType: String?) = Unit
    override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
}

/** Disables Nagle's algorithm: tiny mouse/keyboard messages must leave immediately. */
class NoDelaySocketFactory(private val d: SocketFactory = SocketFactory.getDefault()) : SocketFactory() {
    private fun Socket.tune(): Socket = apply { tcpNoDelay = true }
    override fun createSocket(): Socket = d.createSocket().tune()
    override fun createSocket(host: String?, port: Int): Socket = d.createSocket(host, port).tune()
    override fun createSocket(host: String?, port: Int, localHost: InetAddress?, localPort: Int): Socket = d.createSocket(host, port, localHost, localPort).tune()
    override fun createSocket(host: InetAddress?, port: Int): Socket = d.createSocket(host, port).tune()
    override fun createSocket(address: InetAddress?, port: Int, localAddress: InetAddress?, localPort: Int): Socket = d.createSocket(address, port, localAddress, localPort).tune()
}

object Tls {
    fun client(profile: Profile, pinnedSpki: ByteArray?, pairing: Boolean): OkHttpClient {
        val b = OkHttpClient.Builder()
            .connectTimeout(8, TimeUnit.SECONDS)
            .readTimeout(0, TimeUnit.MILLISECONDS)
            .pingInterval(20, TimeUnit.SECONDS)
            .socketFactory(NoDelaySocketFactory())
        if (profile.pinnedTls) { // direct / LAN: the laptop's own certificate, authenticated by key pin (not by hostname)
            val tm: X509TrustManager = if (pairing || pinnedSpki == null) PairingTrustManager else PinnedTrustManager(pinnedSpki)
            val ctx = SSLContext.getInstance("TLS").apply { init(null, arrayOf(tm), SecureRandom()) }
            b.sslSocketFactory(ctx.socketFactory, tm).hostnameVerifier { _, _ -> true }
        } // tunnel profiles use the normal system trust store (Cloudflare's certificate)
        return b.build()
    }

    fun plainClient(): OkHttpClient = OkHttpClient.Builder().connectTimeout(5, TimeUnit.SECONDS).readTimeout(5, TimeUnit.SECONDS).build()
}
