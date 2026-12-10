package com.remotelink.security

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import com.remotelink.core.AppLog
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Credential storage: values are AES-256-GCM encrypted with a key that lives in the Android Keystore
 * (hardware-backed where available) and never leaves it. The account password is NOT stored - only the
 * rotating refresh token, the laptop's pinned identity key and non-secret ids.
 */
class SecureStore(context: Context) {
    private val prefs = context.getSharedPreferences("rl_secure", Context.MODE_PRIVATE)

    private fun key(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        gen.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return gen.generateKey()
    }

    @Synchronized
    fun put(name: String, value: String?) {
        if (value == null) { prefs.edit().remove(name).apply(); return }
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.ENCRYPT_MODE, key())
        val ct = c.doFinal(value.toByteArray(Charsets.UTF_8))
        val packed = Base64.encodeToString(c.iv, Base64.NO_WRAP) + ":" + Base64.encodeToString(ct, Base64.NO_WRAP)
        check(prefs.edit().putString(name, packed).commit()) { "Could not save paired-device credentials" }
    }

    @Synchronized
    fun get(name: String): String? {
        val packed = prefs.getString(name, null) ?: return null
        return try {
            val (iv, ct) = packed.split(":").map { Base64.decode(it, Base64.NO_WRAP) }
            val c = Cipher.getInstance("AES/GCM/NoPadding")
            c.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, iv))
            String(c.doFinal(ct), Charsets.UTF_8)
        } catch (e: Exception) {
            AppLog.w("secure value '$name' unreadable; discarding", e) // e.g. keystore key lost after a restore
            prefs.edit().remove(name).apply()
            null
        }
    }

    @Synchronized fun clearSession() { put(K_REFRESH, null) }
    @Synchronized fun clearAll() { prefs.edit().clear().apply() }

    var refreshToken: String?
        get() = get(K_REFRESH)
        set(v) = put(K_REFRESH, v)

    /** The laptop's identity key (SPKI DER) the user confirmed on first pairing. */
    var pinnedSpki: ByteArray?
        get() = get(K_PIN)?.let { Base64.decode(it, Base64.NO_WRAP) }
        set(v) = put(K_PIN, v?.let { Base64.encodeToString(it, Base64.NO_WRAP) })

    companion object {
        private const val ALIAS = "remotelink_master_v1"
        const val K_REFRESH = "refresh"
        const val K_PIN = "pin"
    }
}
