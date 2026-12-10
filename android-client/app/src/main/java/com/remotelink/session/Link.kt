package com.remotelink.session

import com.remotelink.core.AppLog
import com.remotelink.security.ChannelException
import com.remotelink.security.ClientHandshake
import com.remotelink.security.SecureChannel
import com.remotelink.security.Tls
import com.remotelink.security.Wire
import java.io.IOException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.withTimeout
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import org.json.JSONException
import org.json.JSONObject

/** One WebSocket connection: TLS (pinned or system) -> end-to-end handshake -> encrypted JSON/binary records. */
class Link(
    val profile: Profile,
    private val pinnedSpki: ByteArray?,
    private val pairing: Boolean,
    private val onJson: (Link, JSONObject) -> Unit,
    private val onBinary: (Link, ByteArray) -> Unit,
    private val onClose: (Link, Int, String) -> Unit,
) {
    private val client = Tls.client(profile, pinnedSpki, pairing)
    private val hs = ClientHandshake(if (pairing) null else pinnedSpki)
    private val handshakeDone = CompletableDeferred<ByteArray>()
    private val sendLock = Any()
    private var ws: WebSocket? = null
    @Volatile private var chan: SecureChannel? = null
    @Volatile var closed = false
        private set

    /** Connects and completes the handshake; returns the laptop's identity key (SPKI DER). */
    suspend fun open(timeoutMs: Long): ByteArray {
        ws = client.newWebSocket(Request.Builder().url(profile.url).build(), Listener())
        try {
            return withTimeout(timeoutMs) { handshakeDone.await() }
        } catch (e: Throwable) {
            cancel()
            throw e
        }
    }

    fun sendJson(obj: JSONObject): Boolean = send(Wire.KIND_JSON, obj.toString().toByteArray(Charsets.UTF_8))
    fun sendBinary(payload: ByteArray): Boolean = send(Wire.KIND_BIN, payload)
    fun queuedBytes(): Long = ws?.queueSize() ?: 0L

    private fun send(kind: Int, data: ByteArray): Boolean {
        val c = chan ?: return false
        synchronized(sendLock) { // seal + enqueue must stay in order (strictly increasing counters)
            val sock = ws ?: return false
            return sock.send(c.seal(kind, data).toByteString())
        }
    }

    fun close(code: Int = 1000, reason: String = "") {
        closed = true
        ws?.close(code, reason)
    }

    fun cancel() {
        closed = true
        ws?.cancel()
    }

    private inner class Listener : WebSocketListener() {
        override fun onOpen(webSocket: WebSocket, response: Response) {
            val hello = JSONObject().put("t", "hello").put("v", 1)
                .put("cpub", Wire.b64(hs.cpub)).put("cn", Wire.b64(hs.cn))
            webSocket.send(hello.toString())
        }

        override fun onMessage(webSocket: WebSocket, text: String) {
            if (chan != null) return
            try {
                val o = JSONObject(text)
                val r = hs.finish(
                    Wire.unb64(o.getString("spub")), Wire.unb64(o.getString("sn")),
                    Wire.unb64(o.getString("id")), Wire.unb64(o.getString("sig")),
                )
                chan = r.channel
                handshakeDone.complete(r.identitySpki)
            } catch (e: Exception) { // bad signature / wrong pinned identity / malformed reply
                AppLog.w("handshake with ${profile.name} rejected", e)
                handshakeDone.completeExceptionally(if (e is ChannelException) e else ChannelException("bad handshake reply"))
                webSocket.cancel()
            }
        }

        override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
            val c = chan ?: return
            try {
                val (kind, pt) = c.open(bytes.toByteArray())
                if (kind == Wire.KIND_JSON) onJson(this@Link, JSONObject(String(pt, Charsets.UTF_8))) else onBinary(this@Link, pt)
            } catch (e: ChannelException) {
                AppLog.e("secure channel error: ${e.message}")
                cancel()
            } catch (e: JSONException) {
                AppLog.w("bad JSON from laptop", e)
            }
        }

        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
            webSocket.close(code, reason)
        }

        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
            closed = true
            handshakeDone.completeExceptionally(IOException("closed ($code)"))
            onClose(this@Link, code, reason)
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            closed = true
            handshakeDone.completeExceptionally(t)
            onClose(this@Link, 1006, t.message ?: t.javaClass.simpleName)
        }
    }
}
