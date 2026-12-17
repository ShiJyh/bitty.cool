package cool.bitty.watch.voice

import android.content.Context
import android.media.AudioFormat
import android.media.AudioTrack
import android.util.Log
import cool.bitty.watch.Spoken
import cool.bitty.watch.await
import cool.bitty.watch.server.Credentials
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.channels.ReceiveChannel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

/**
 * Bitty's voice on the worker (apps/worker, through Bitty's server):
 * each part of a reply is made there, the next while this one plays, and
 * played here. A part the worker can't make, and the rest of the reply
 * after it, are said in the watch's own voice ([fallback]); [onFailed]
 * hears of it.
 */
class WorkerVoice(
    context: Context,
    private val http: OkHttpClient,
    private val home: suspend () -> Credentials.Home?,
    private val fallback: WatchVoice,
    private val onFailed: () -> Unit = {},
) {
    private val focus = Speech.Focus(context)

    /** Says each part as it arrives and returns when the last is said, once
     * `parts` is closed: false when nothing could say it. Cancelled, it stops.
     * `spoken` says in which voice, the watch's included if it takes over. */
    suspend fun say(parts: ReceiveChannel<String>, spoken: Spoken): Boolean {
        val where = home() ?: return fallback.say(parts, spoken)
        return coroutineScope {
            // one part made ahead while the one before it plays
            val made = Channel<Pair<String, Deferred<ByteArray?>>>(capacity = 1)
            launch {
                for (text in parts) made.send(text to async { make(where, text, spoken.workerVoice) })
                made.close()
            }
            var rest: Channel<String>? = null
            focus.holding {
                play { write ->
                    for ((text, audio) in made) {
                        val pcm = audio.await()
                        if (pcm == null) {
                            // the worker failed: this part and those after it in the watch's voice
                            val left = Channel<String>(Channel.UNLIMITED).also { rest = it }
                            left.trySend(text)
                            launch {
                                for ((after, ahead) in made) {
                                    ahead.cancel()
                                    left.send(after)
                                }
                                left.close()
                            }
                            break
                        }
                        write(pcm)
                    }
                }
            }
            rest?.let { fallback.say(it, spoken) } ?: true
        }
    }

    /** Plays what `fill` writes, and returns once it has all been heard. */
    private suspend fun play(fill: suspend (write: suspend (ByteArray) -> Unit) -> Unit) = withContext(Dispatchers.IO) {
        val track = AudioTrack.Builder()
            .setAudioAttributes(Speech.ATTRIBUTES)
            .setAudioFormat(
                AudioFormat.Builder()
                    .setSampleRate(RATE)
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .build(),
            )
            .setTransferMode(AudioTrack.MODE_STREAM)
            .setBufferSizeInBytes(RATE) // half a second
            .build()
        var frames = 0
        try {
            track.play()
            fill { pcm ->
                var at = 0
                while (at < pcm.size) {
                    ensureActive()
                    val wrote = track.write(pcm, at, minOf(CHUNK, pcm.size - at))
                    if (wrote <= 0) break
                    at += wrote
                }
                frames += pcm.size / 2
            }
            // what's written is still playing: wait for its end, unless the
            // track stopped moving (its output went away)
            var stalled = 0
            var head = track.playbackHeadPosition
            while (head < frames && stalled < STALLED_POLLS) {
                ensureActive()
                delay(40)
                val now = track.playbackHeadPosition
                stalled = if (now == head) stalled + 1 else 0
                head = now
            }
        } finally {
            track.pause()
            track.flush()
            track.release()
        }
    }

    /** The worker's voices (id, name, about) that speak `language` (Whisper's
     * code); a worker from before voices said their language has English only. */
    suspend fun voices(home: Credentials.Home, language: String = "en"): List<Triple<String, String, String>> {
        val request = Request.Builder()
            .url(home.url.resolve("v1/voice/voices")!!)
            .header("Authorization", "Bearer ${home.key}")
            .build()
        return http.newCall(request).await { response ->
            if (!response.isSuccessful) throw IOException("Bitty's server answered ${response.code}")
            Json.parseToJsonElement(response.body.string()).jsonArray.map { it.jsonObject }
                .filter { (it["language"]?.jsonPrimitive?.contentOrNull ?: "en") == language }
                .map { Triple(it["id"]!!.jsonPrimitive.content, it["name"]!!.jsonPrimitive.content, it["about"]!!.jsonPrimitive.content) }
        }
    }

    /** The part as 24 kHz PCM from the worker, or null when it can't be made. */
    private suspend fun make(home: Credentials.Home, text: String, voice: String?): ByteArray? {
        val body = buildJsonObject {
            put("text", text)
            voice?.let { put("voice", it) }
        }.toString()
        val request = Request.Builder()
            .url(home.url.resolve("v1/voice/say")!!)
            .header("Authorization", "Bearer ${home.key}")
            .post(body.toRequestBody(JSON))
            .build()
        // a worker busy with the night's transcripts answers late or never:
        // the watch's own voice says it instead, before the silence is awkward
        val call = http.newCall(request).apply { timeout().timeout(SAY_S, TimeUnit.SECONDS) }
        return try {
            call.await { response ->
                if (!response.isSuccessful) throw IOException("Bitty's server answered ${response.code}")
                if (response.header("X-Sample-Rate") != RATE.toString()) throw IOException("not $RATE Hz")
                response.body.bytes()
            }
        } catch (e: IOException) {
            Log.w(TAG, "the worker didn't say it", e)
            onFailed()
            null
        }
    }

    private companion object {
        const val TAG = "BittyWorkerVoice"
        const val RATE = 24_000
        const val CHUNK = 4_800

        /** how long one part may take to make */
        const val SAY_S = 8L

        /** a second without the track moving, and it's let go */
        const val STALLED_POLLS = 25
        val JSON = "application/json".toMediaType()
    }
}
