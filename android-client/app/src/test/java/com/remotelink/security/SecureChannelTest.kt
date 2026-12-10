package com.remotelink.security

import java.security.KeyFactory
import java.security.KeyPair
import java.security.spec.PKCS8EncodedKeySpec
import java.security.spec.X509EncodedKeySpec
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

/** Known-answer test: the vectors were produced by the Python agent (tools/gen_vectors.py). */
class SecureChannelTest {
    private val v: Map<String, String> = javaClass.classLoader!!.getResourceAsStream("channel_vectors.txt")!!
        .bufferedReader().readLines().filter { it.contains("=") }.associate { it.substringBefore("=") to it.substringAfter("=") }

    private fun b(key: String) = Wire.unb64(v.getValue(key))
    private fun hexToBytes(s: String) = s.chunked(2).map { it.toInt(16).toByte() }.toByteArray()

    private fun clientHandshake(pinned: ByteArray? = null): ClientHandshake {
        val kf = KeyFactory.getInstance("EC")
        val priv = kf.generatePrivate(PKCS8EncodedKeySpec(b("client_priv_pkcs8")))
        val pub = kf.generatePublic(X509EncodedKeySpec(b("client_pub_spki")))
        return ClientHandshake(pinned, KeyPair(pub, priv), b("cn"))
    }

    @Test
    fun handshakeAndRecordsMatchPython() {
        val result = clientHandshake().finish(b("spub"), b("sn"), b("id"), b("sig"))
        assertArrayEquals(b("id"), result.identitySpki)
        val ch = result.channel
        val (k0, p0) = ch.open(b("s2c_frame_0"))
        assertEquals(Wire.KIND_JSON, k0)
        assertEquals(v.getValue("s2c_pt_0"), String(p0, Charsets.UTF_8))
        val (k1, p1) = ch.open(b("s2c_frame_1"))
        assertEquals(Wire.KIND_BIN, k1)
        assertArrayEquals(hexToBytes(v.getValue("s2c_pt_1_hex")), p1)
        // our own output must be byte-identical to what the Python side produced (AES-GCM is deterministic)
        assertArrayEquals(b("c2s_frame_0"), ch.seal(Wire.KIND_JSON, v.getValue("c2s_pt_0").toByteArray()))
        assertArrayEquals(b("c2s_frame_1"), ch.seal(Wire.KIND_BIN, hexToBytes(v.getValue("c2s_pt_1_hex"))))
    }

    @Test
    fun rejectsReplayTamperAndWrongPin() {
        val ch = clientHandshake().finish(b("spub"), b("sn"), b("id"), b("sig")).channel
        ch.open(b("s2c_frame_0"))
        assertThrows(ChannelException::class.java) { ch.open(b("s2c_frame_0")) } // replay
        val tampered = b("s2c_frame_1").also { it[it.size - 1] = (it[it.size - 1].toInt() xor 1).toByte() }
        assertThrows(ChannelException::class.java) { ch.open(tampered) }
        val badSig = b("sig").also { it[it.size - 1] = (it[it.size - 1].toInt() xor 1).toByte() }
        assertThrows(ChannelException::class.java) { clientHandshake().finish(b("spub"), b("sn"), b("id"), badSig) }
        assertThrows(ChannelException::class.java) { clientHandshake(pinned = ByteArray(91)).finish(b("spub"), b("sn"), b("id"), b("sig")) }
    }

    @Test
    fun fingerprintFormat() {
        val f = Wire.fingerprint(b("id"))
        assertEquals(16, f.split(" ").size)
        assertEquals(4, Wire.fingerprintShort(b("id")).split(" ").size)
    }
}
