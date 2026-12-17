package cool.bitty.watch.ambient

import android.util.Log
import cool.bitty.watch.await
import cool.bitty.watch.server.Credentials
import java.io.File
import java.io.IOException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody

/** The recorded pieces on the watch, and sending them home. A piece is named
 * for when it started (epoch ms), so the oldest sorts first; one still being
 * written has another name (see [Recorder]). */
object Uploads {
    private const val TAG = "BittyAmbient"
    private val NAME = Regex("""\d{13}\.ogg""")
    private val OGG = "audio/ogg".toMediaType()

    /** What home's answer `code` means for a piece: unpaired (it's kept for
     * that server), no database yet or an older server is for later; a piece
     * it can never take, refused. */
    internal fun answered(code: Int): Sent = when (code) {
        in 200..299 -> Sent.Kept
        400, 413, 415, 422 -> Sent.Refused
        else -> Sent.Later
    }

    /** The finished pieces waiting to be sent, oldest first. */
    fun waiting(dir: File): List<File> =
        dir.listFiles().orEmpty()
            .filter { it.isFile && NAME.matches(it.name) }
            .sortedBy { it.name }

    /** Drops the oldest waiting pieces while together they come to more than
     * `maxBytes`: when home has been out of reach that long, the watch's
     * storage matters more than the oldest hours. Gives how many it dropped. */
    fun trim(dir: File, maxBytes: Long): Int {
        val pieces = waiting(dir).toMutableList()
        var total = pieces.sumOf { it.length() }
        var dropped = 0
        while (total > maxBytes && pieces.isNotEmpty()) {
            val oldest = pieces.removeAt(0)
            total -= oldest.length()
            oldest.delete()
            dropped++
        }
        return dropped
    }

    /** What came of sending a piece. */
    enum class Sent {
        /** home has it */
        Kept,

        /** not now: home out of reach, or not ready for it */
        Later,

        /** never: home refuses this piece itself (too big, a bad name) */
        Refused,
    }

    /**
     * Sends home every finished piece in `dir`, oldest first, deleting each
     * once home has it, or once home refuses it for good (kept, it would
     * hold back every piece after it); stops at the first that can't go now
     * (they wait for the next try). Only then, if what's left is more than `maxBytes`, the
     * oldest are dropped. Gives how many were dropped.
     */
    suspend fun drain(
        http: OkHttpClient,
        credentials: Credentials,
        dir: File,
        battery: () -> String,
        maxBytes: Long,
    ): Int {
        val home = withContext(Dispatchers.IO) { credentials.load() } ?: return 0
        for (file in waiting(dir)) {
            // what listening did since it last said goes with the first piece
            val counts = Counts.take()
            when (send(http, home, file, battery(), counts?.line)) {
                Sent.Kept -> Unit
                Sent.Refused -> {
                    counts?.putBack()
                    Log.w(TAG, "home refused a piece for good: dropped")
                }
                Sent.Later -> {
                    counts?.putBack()
                    break
                }
            }
            file.delete()
        }
        return withContext(Dispatchers.IO) { trim(dir, maxBytes) }
    }

    /** Sends one piece home, with the battery as it is now (`"<percent>"`,
     * plus `" charging"` when it is), so home can tell what listening costs. */
    suspend fun send(http: OkHttpClient, home: Credentials.Home, file: File, battery: String, counts: String? = null): Sent {
        val request = Request.Builder()
            .url(home.url.resolve("v1/ambient/${file.name}")!!)
            .header("Authorization", "Bearer ${home.key}")
            .header("X-Bitty-Battery", battery)
            .apply { if (counts != null) header("X-Bitty-Listening", counts) }
            .put(file.asRequestBody(OGG))
            .build()
        return try {
            http.newCall(request).await { response ->
                if (!response.isSuccessful) Log.w(TAG, "home answered ${response.code} for a piece")
                answered(response.code)
            }
        } catch (e: IOException) {
            Log.i(TAG, "couldn't send a piece now", e)
            Sent.Later
        }
    }
}
