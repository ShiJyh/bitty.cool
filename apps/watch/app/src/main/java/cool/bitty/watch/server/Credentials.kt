package cool.bitty.watch.server

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.core.content.edit
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

/**
 * The Bitty server this watch is paired with, and the key it made for it. The
 * key is kept encrypted with an AES key that never leaves the watch's Android
 * Keystore; the app is excluded from backups, so neither travels. The server
 * keeps only the key's digest.
 */
class Credentials(context: Context) {
    data class Home(val url: HttpUrl, val key: String)

    private val prefs = context.getSharedPreferences("hermes", Context.MODE_PRIVATE)

    @Volatile
    private var opened: Pair<String, Home>? = null

    fun save(url: HttpUrl, key: String) {
        val cipher = Cipher.getInstance(TRANSFORMATION).apply { init(Cipher.ENCRYPT_MODE, secretKey()) }
        val sealed = cipher.doFinal(key.toByteArray())
        prefs.edit(commit = true) {
            putString(URL, url.toString())
            putString(IV, Base64.encodeToString(cipher.iv, Base64.NO_WRAP))
            putString(KEY, Base64.encodeToString(sealed, Base64.NO_WRAP))
        }
    }

    /** Whether a server's key is kept, without opening it (the Keystore is slow). */
    fun paired(): Boolean = prefs.contains(KEY)

    /** Forgets the server: the watch asks to be paired again. */
    fun clear() {
        prefs.edit(commit = true) { clear() }
        opened = null
    }

    /**
     * The address and its key, read together so a key saved meanwhile is never
     * paired with another address; null until the watch is paired, or if
     * what's stored can't be read.
     */
    fun load(): Home? {
        val stored = prefs.all
        val url = (stored[URL] as? String)?.toHttpUrlOrNull() ?: return null
        val iv = stored[IV] as? String ?: return null
        val sealed = stored[KEY] as? String ?: return null
        // the Keystore is slow to ask: once per key, which a new one replaces
        opened?.let { (was, home) -> if (was == sealed && home.url == url) return home }
        return runCatching {
            val cipher = Cipher.getInstance(TRANSFORMATION).apply {
                init(Cipher.DECRYPT_MODE, secretKey(), GCMParameterSpec(128, Base64.decode(iv, Base64.NO_WRAP)))
            }
            Home(url, String(cipher.doFinal(Base64.decode(sealed, Base64.NO_WRAP))))
        }.getOrNull()?.also { opened = sealed to it }
    }

    private fun secretKey(): SecretKey {
        val store = KeyStore.getInstance(KEYSTORE).apply { load(null) }
        (store.getEntry(ALIAS, null) as? KeyStore.SecretKeyEntry)?.let { return it.secretKey }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE)
        generator.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build(),
        )
        return generator.generateKey()
    }

    private companion object {
        const val KEYSTORE = "AndroidKeyStore"
        const val ALIAS = "hermes-key"
        const val TRANSFORMATION = "AES/GCM/NoPadding"
        const val URL = "url"
        const val IV = "key_iv"
        const val KEY = "key"
    }
}
