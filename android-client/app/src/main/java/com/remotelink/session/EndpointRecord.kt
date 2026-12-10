package com.remotelink.session

import java.security.KeyFactory
import java.security.MessageDigest
import java.security.Signature
import java.security.spec.X509EncodedKeySpec
import java.util.Base64

/**
 * The laptop's signed, expiring "where am I reachable right now" record (see windows-agent/network/rendezvous.py).
 *
 *     rl1.<b64url(payload)>.<b64url(DER ECDSA-SHA256 signature)>        payload = "<issued>|<ttl>|<tunnel hostname>"
 *
 * The signature is made with the laptop identity key the phone pinned at pairing, so a forged record is rejected; the
 * record is only valid for `ttl` seconds, so old tunnel URLs expire on their own; and a record older than one already
 * seen is ignored (rollback protection). A verified record still only says *where to try* - the end-to-end handshake
 * (pinned key, AES-GCM) remains the trust boundary. Pure JVM code so it can be unit-tested off-device.
 */
data class Endpoint(val host: String, val issued: Long, val ttl: Long) {
    val expires: Long get() = issued + ttl
    fun url(): String = "https://$host"
}

class RecordException(message: String) : Exception(message)

object EndpointRecord {
    private const val PREFIX = "rl1"
    private val CONTEXT = "RL1-endpoint".toByteArray(Charsets.US_ASCII)
    const val SKEW_SECONDS = 900L
    private val HOST = Regex("^(?=.{4,200}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,24}$")
    /** What a record looks like inside DNS TXT data / ntfy JSON (url-safe base64 only: no escaping can hide it). */
    private val FIND = Regex("rl1\\.[A-Za-z0-9_-]+\\.[A-Za-z0-9_-]+")

    private fun unb64(s: String): ByteArray = try {
        Base64.getUrlDecoder().decode(s)
    } catch (e: IllegalArgumentException) {
        throw RecordException("bad base64")
    }

    fun normaliseHost(s: String): String {
        val h = s.trim().lowercase().removePrefix("https://").removePrefix("http://").removePrefix("wss://").substringBefore("/").substringBefore(":")
        if (!HOST.matches(h)) throw RecordException("not a valid hostname")
        return h
    }

    private class Parsed(val ep: Endpoint, val payload: ByteArray, val sig: ByteArray)

    private fun parse(record: String): Parsed {
        val parts = record.trim().trim('"').split(".")
        if (parts.size != 3 || parts[0] != PREFIX) throw RecordException("not an rl1 record")
        val payload = unb64(parts[1])
        val sig = unb64(parts[2])
        val f = String(payload, Charsets.US_ASCII).split("|")
        if (f.size != 3) throw RecordException("malformed payload")
        val issued = f[0].toLongOrNull() ?: throw RecordException("malformed payload")
        val ttl = f[1].toLongOrNull() ?: throw RecordException("malformed payload")
        if (ttl !in 60..7200) throw RecordException("unreasonable ttl")
        return Parsed(Endpoint(normaliseHost(f[2]), issued, ttl), payload, sig)
    }

    /** Syntax check only: used before the first pairing, when the phone has no pinned key to verify against. */
    fun parseUnverified(record: String): Endpoint = parse(record).ep

    /** Throws RecordException unless [record] is well-formed, signed by [spki] (when given), current and not older than [newestSeen]. */
    fun verify(record: String, spki: ByteArray?, nowSec: Long, newestSeen: Long = 0L): Endpoint {
        val p = parse(record)
        if (spki != null) {
            val ok = try {
                val key = KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(spki))
                Signature.getInstance("SHA256withECDSA").run {
                    initVerify(key)
                    update(CONTEXT)
                    update(p.payload)
                    verify(p.sig)
                }
            } catch (e: Exception) {
                false
            }
            if (!ok) throw RecordException("bad signature")
        }
        if (p.ep.issued > nowSec + SKEW_SECONDS) throw RecordException("issued in the future")
        if (nowSec > p.ep.expires + SKEW_SECONDS) throw RecordException("expired")
        if (p.ep.issued < newestSeen) throw RecordException("older than the newest record already seen")
        return p.ep
    }

    /** Every rl1 record found anywhere in [text] (a DoH JSON answer, an ntfy poll response, a raw TXT string). */
    fun extract(text: String): List<String> = FIND.findAll(text).map { it.value }.distinct().toList()

    /** The newest valid endpoint among [records]; invalid, forged, expired or older-than-seen ones are ignored. */
    fun pickNewest(records: List<String>, spki: ByteArray?, nowSec: Long, newestSeen: Long = 0L): Endpoint? =
        records.mapNotNull { runCatching { verify(it, spki, nowSec, newestSeen) }.getOrNull() }.maxByOrNull { it.issued }

    /** The ntfy.sh topic both sides derive from the pinned identity key (unguessable without it). */
    fun ntfyTopic(spki: ByteArray): String {
        val d = MessageDigest.getInstance("SHA-256").digest("RL1-ntfy-topic".toByteArray(Charsets.US_ASCII) + spki)
        return "rl1-" + d.joinToString("") { "%02x".format(it) }.take(32)
    }
}
