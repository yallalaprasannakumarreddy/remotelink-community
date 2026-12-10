package com.remotelink.security

import java.nio.ByteBuffer
import java.security.KeyFactory
import java.security.KeyPair
import java.security.KeyPairGenerator
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.Signature
import java.security.interfaces.ECPublicKey
import java.security.spec.ECGenParameterSpec
import java.security.spec.X509EncodedKeySpec
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.KeyAgreement
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

/**
 * End-to-end secure channel used inside the WebSocket (mirror of windows-agent/remotelink_agent/security/channel.py).
 *
 * Signed ephemeral ECDH (P-256). The laptop proves its identity by signing the handshake transcript with its
 * long-term key; the phone pins that key (SPKI) the first time the user confirms the fingerprint. Records are
 * AES-256-GCM with strictly increasing counters. Pure JVM code so it can be unit-tested without Android.
 */
class ChannelException(message: String) : Exception(message)

object Wire {
    const val KIND_JSON = 1
    const val KIND_BIN = 2

    fun lp(b: ByteArray): ByteArray {
        require(b.size <= 0xFFFF) { "field too long" }
        return byteArrayOf((b.size shr 8).toByte(), b.size.toByte()) + b
    }

    fun sha256(vararg parts: ByteArray): ByteArray {
        val md = MessageDigest.getInstance("SHA-256")
        parts.forEach { md.update(it) }
        return md.digest()
    }

    fun hmac(key: ByteArray, data: ByteArray): ByteArray {
        val m = Mac.getInstance("HmacSHA256")
        m.init(SecretKeySpec(key, "HmacSHA256"))
        return m.doFinal(data)
    }

    fun transcriptHash(cpub: ByteArray, cn: ByteArray, spub: ByteArray, sn: ByteArray, id: ByteArray): ByteArray =
        sha256("RL1-handshake".toByteArray(Charsets.US_ASCII), lp(cpub), lp(cn), lp(spub), lp(sn), lp(id))

    /** Returns (client->server key, server->client key). */
    fun deriveKeys(shared: ByteArray, cn: ByteArray, sn: ByteArray, th: ByteArray): Pair<ByteArray, ByteArray> {
        val prk = hmac(cn + sn, shared)
        val info = "RL1-keys".toByteArray(Charsets.US_ASCII) + th
        val t1 = hmac(prk, info + byteArrayOf(1))
        val t2 = hmac(prk, t1 + info + byteArrayOf(2))
        return t1 to t2
    }

    fun b64(b: ByteArray): String = Base64.getEncoder().encodeToString(b)
    fun unb64(s: String): ByteArray = try {
        Base64.getDecoder().decode(s)
    } catch (e: IllegalArgumentException) {
        throw ChannelException("bad base64")
    }

    fun hex(b: ByteArray): String = b.joinToString("") { "%02x".format(it) }

    /** Full SHA-256 fingerprint of the identity key, upper-case, grouped by 4 ("AB12 CD34 ..."). */
    fun fingerprint(spki: ByteArray): String = hex(sha256(spki)).uppercase().chunked(4).joinToString(" ")

    /** The short form the laptop window shows (first 16 hex digits). */
    fun fingerprintShort(spki: ByteArray): String = fingerprint(spki).split(" ").take(4).joinToString(" ")
}

class SecureChannel(sendKey: ByteArray, recvKey: ByteArray) {
    private val sendSpec = SecretKeySpec(sendKey, "AES")
    private val recvSpec = SecretKeySpec(recvKey, "AES")
    private var sendCtr = 0L
    private var recvCtr = -1L

    private fun nonce(ctr: Long): ByteArray = ByteBuffer.allocate(12).putInt(0).putLong(ctr).array()

    /** Not thread-safe with respect to send order: callers must hold a lock around seal()+socket.send(). */
    @Synchronized
    fun seal(kind: Int, plaintext: ByteArray): ByteArray {
        val ctr = sendCtr++
        val hdr = ByteBuffer.allocate(9).put(kind.toByte()).putLong(ctr).array()
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.ENCRYPT_MODE, sendSpec, GCMParameterSpec(128, nonce(ctr)))
        c.updateAAD(hdr)
        return hdr + c.doFinal(plaintext)
    }

    @Synchronized
    fun open(data: ByteArray): Pair<Int, ByteArray> {
        if (data.size < 9 + 16) throw ChannelException("short frame")
        val hdr = data.copyOfRange(0, 9)
        val kind = hdr[0].toInt() and 0xFF
        val ctr = ByteBuffer.wrap(hdr, 1, 8).long
        if (ctr < 0 || ctr <= recvCtr) throw ChannelException("replayed or reordered frame")
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.DECRYPT_MODE, recvSpec, GCMParameterSpec(128, nonce(ctr)))
        c.updateAAD(hdr)
        val pt = try {
            c.doFinal(data, 9, data.size - 9)
        } catch (e: Exception) {
            throw ChannelException("authentication failed")
        }
        recvCtr = ctr
        return kind to pt
    }
}

class ClientHandshake(
    private val pinnedSpki: ByteArray?,
    keyPair: KeyPair? = null, // injectable for known-answer tests only
    nonce: ByteArray? = null,
) {
    private val kp: KeyPair = keyPair ?: KeyPairGenerator.getInstance("EC")
        .apply { initialize(ECGenParameterSpec("secp256r1")) }.generateKeyPair()
    val cpub: ByteArray = kp.public.encoded
    val cn: ByteArray = nonce ?: ByteArray(16).also { SecureRandom().nextBytes(it) }

    class Result(val channel: SecureChannel, val identitySpki: ByteArray)

    /** Verifies the laptop's signature (and the pin, if one is stored) and derives the session keys. */
    fun finish(spub: ByteArray, sn: ByteArray, identity: ByteArray, sig: ByteArray): Result {
        if (pinnedSpki != null && !MessageDigest.isEqual(pinnedSpki, identity)) {
            throw ChannelException("This is not the laptop you paired with (identity key changed)")
        }
        val kf = KeyFactory.getInstance("EC")
        val idKey = try {
            kf.generatePublic(X509EncodedKeySpec(identity))
        } catch (e: Exception) {
            throw ChannelException("bad identity key")
        }
        if ((idKey as? ECPublicKey)?.params?.curve?.field?.fieldSize != 256) throw ChannelException("identity key must be P-256")
        val th = Wire.transcriptHash(cpub, cn, spub, sn, identity)
        val ok = try {
            Signature.getInstance("SHA256withECDSA").run {
                initVerify(idKey)
                update("RL1-server-sig".toByteArray(Charsets.US_ASCII) + th)
                verify(sig)
            }
        } catch (e: Exception) {
            false
        }
        if (!ok) throw ChannelException("bad server signature")
        val srv = try {
            kf.generatePublic(X509EncodedKeySpec(spub))
        } catch (e: Exception) {
            throw ChannelException("bad server key")
        }
        val shared = KeyAgreement.getInstance("ECDH").run {
            init(kp.private)
            doPhase(srv, true)
            generateSecret()
        }
        val (c2s, s2c) = Wire.deriveKeys(shared, cn, sn, th)
        return Result(SecureChannel(sendKey = c2s, recvKey = s2c), identity)
    }
}
