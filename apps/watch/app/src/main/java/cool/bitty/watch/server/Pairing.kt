package cool.bitty.watch.server

import cool.bitty.watch.await
import java.io.IOException
import java.security.MessageDigest
import java.security.SecureRandom
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

/**
 * Pairing with a Bitty server: the watch makes its own key and sends only its
 * SHA-256, with the watch's name. The server answers with a code to show,
 * which the user types in Bitty's console; meanwhile the watch asks, with its
 * key, whether it's paired yet. With a one-time pass from the console (over
 * adb), it's paired at once.
 */
class Pairing(private val http: OkHttpClient) {
    sealed interface Asked {
        data class Code(val code: String) : Asked
        data object Paired : Asked
    }

    enum class Status { Paired, Waiting, Gone }

    /** Asks `server` to pair this watch, named `name`, with `key`. */
    suspend fun ask(server: HttpUrl, name: String, key: String, adbPass: String? = null): Asked {
        val body = buildJsonObject {
            put("name", name)
            put("key_sha256", digest(key))
            adbPass?.let { put("adb_pass", it) }
        }.toString()
        val request = Request.Builder().url(server.resolve("v1/pair")!!).post(body.toRequestBody(JSON)).build()
        return http.newCall(request).await { response ->
            val text = response.body.string()
            if (!response.isSuccessful) throw Refused(response.code, text.take(300).ifBlank { "the server answered ${response.code}" })
            val answer = Json.parseToJsonElement(text).jsonObject
            if (answer["paired"]?.jsonPrimitive?.booleanOrNull == true) {
                Asked.Paired
            } else {
                Asked.Code(answer["code"]?.jsonPrimitive?.contentOrNull ?: throw IOException("no code in the answer"))
            }
        }
    }

    /** Whether the code was typed yet; Gone when it expired or pairing was closed. */
    suspend fun status(server: HttpUrl, key: String): Status {
        val request = Request.Builder().url(server.resolve("v1/pair/status")!!).header("Authorization", "Bearer $key").build()
        return http.newCall(request).await { response ->
            when {
                response.code == 404 -> Status.Gone
                !response.isSuccessful -> throw IOException("the server answered ${response.code}")
                Json.parseToJsonElement(response.body.string()).jsonObject["paired"]?.jsonPrimitive?.booleanOrNull == true -> Status.Paired
                else -> Status.Waiting
            }
        }
    }

    /** The server said no: pairing isn't open, or the pass is spent; `message` says which. */
    class Refused(val status: Int, message: String) : IOException(message)

    companion object {
        private val JSON = "application/json".toMediaType()

        /** A new key: 32 random bytes, URL-safe base64. */
        fun newKey(): String {
            val bytes = ByteArray(32).also(SecureRandom()::nextBytes)
            return java.util.Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)
        }

        fun digest(key: String): String =
            MessageDigest.getInstance("SHA-256").digest(key.toByteArray()).joinToString("") { "%02x".format(it) }

        /**
         * The server's address as the user typed it: https:// is assumed, and
         * only HTTPS is taken (the key must never cross a network in the
         * clear), but for a debug build's test server on the emulator's host.
         */
        fun address(typed: String, debuggable: Boolean = false): HttpUrl? {
            val trimmed = typed.trim().trimEnd('/').replace(" ", "")
            if (trimmed.isEmpty()) return null
            val url = (if ("://" in trimmed) trimmed else "https://$trimmed").toHttpUrlOrNull() ?: return null
            val testServer = debuggable && url.host == "10.0.2.2"
            if (!url.isHttps && !testServer) return null
            return url.newBuilder().encodedPath("/").query(null).fragment(null).build()
        }
    }
}
