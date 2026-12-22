package cool.bitty.watch.voice

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.SystemClock
import android.speech.SpeechRecognizer
import android.util.Log
import com.konovalov.vad.webrtc.VadWebRTC
import com.konovalov.vad.webrtc.config.FrameSize
import com.konovalov.vad.webrtc.config.Mode
import com.konovalov.vad.webrtc.config.SampleRate
import cool.bitty.watch.VoiceHold
import cool.bitty.watch.await
import cool.bitty.watch.server.Credentials
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.isActive
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

/**
 * Bitty's ears on the worker (apps/worker, through Bitty's server): the
 * watch only records, WebRTC's voice detector says when the user has finished,
 * and the worker says what was said. When it can't (no answer, an
 * error, the microphone busy), the watch's own recognizer listens instead,
 * that once, and [onFallback] lets Bitty ask for it again; [onFailed] hears
 * of each time the worker itself didn't answer.
 */
class WorkerListener(
    private val http: OkHttpClient,
    private val home: suspend () -> Credentials.Home?,
    private val fallback: Listener,
    private val onFailed: () -> Unit = {},
    private val onFallback: () -> Unit,
) : Ears {
    override val available: Boolean get() = true

    @Volatile
    private var heardSpeech = false

    @Volatile
    private var stopped = false

    override val speaking: Boolean get() = heardSpeech || fallback.speaking

    override fun stop() {
        stopped = true
        fallback.stop()
    }

    /** Set for a listen whose speech counts only if it passes (the user's own
     * voice, for a follow-up): what doesn't is as if nothing was said. */
    var accept: (suspend (ByteArray) -> Boolean)? = null

    override suspend fun listen(onPartial: (String) -> Unit): Heard {
        heardSpeech = false
        stopped = false
        val where = home()
        val pcm = if (where != null) record() else null
        if (pcm != null && pcm.isEmpty()) return Heard.Nothing
        if (pcm != null && accept?.invoke(pcm) == false) return Heard.Nothing
        val heard = if (where != null && pcm != null) {
            try {
                hear(where, pcm)
            } catch (e: IOException) {
                Log.w(TAG, "the worker didn't hear it", e)
                onFailed()
                null
            }
        } else {
            null
        }
        if (heard != null) return if (heard.text.isBlank()) Heard.Nothing else heard
        // speech that had to pass a check can't go to the watch's own
        // recognizer, which would hear afresh, unchecked
        if (accept != null || stopped) return Heard.Nothing
        if (!fallback.available) return Heard.Failed(
            if (pcm == null && where != null) SpeechRecognizer.ERROR_AUDIO else Heard.SERVER_UNAVAILABLE,
        )
        onFallback()
        return fallback.listen(onPartial)
    }

    /** What's said next, from its first word to a pause, for something
     * else than a question (learning the user's voice); empty when nothing
     * was said in time, null when the microphone can't be had. */
    suspend fun recordOnce(): ByteArray? {
        heardSpeech = false
        stopped = false
        return record()
    }

    /** Manual foreground hold: keep every frame (including pauses) until
     * release, with the same 30 s cap as VAD. Cancellation never returns PCM.
     * Nothing is persisted: this is just a temporary draft for recognition. */
    @SuppressLint("MissingPermission")
    internal suspend fun recordHeld(hold: VoiceHold, inForeground: () -> Boolean): ByteArray? = withContext(Dispatchers.IO) {
        if (!hold.active || !inForeground()) return@withContext ByteArray(0)
        val minimum = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        if (minimum <= 0) return@withContext null
        val buffer = maxOf(minimum, FRAME_BYTES * 16)
        val recorder = sequenceOf(MediaRecorder.AudioSource.VOICE_RECOGNITION, MediaRecorder.AudioSource.MIC)
            .takeWhile { isActive && hold.active && inForeground() }
            .mapNotNull { source -> startedRecorder(source, buffer) }.firstOrNull() ?: return@withContext null
        val audio = ByteArrayOutputStream()
        try {
            val frame = ByteArray(FRAME_BYTES)
            val until = SystemClock.elapsedRealtime() + MAX_BYTES * 1_000L / (RATE * 2)
            while (isActive && hold.active && inForeground() && audio.size() < MAX_BYTES && SystemClock.elapsedRealtime() < until) {
                // Don't wait on a vendor HAL's blocking read when the user
                // lifts a finger or leaves the activity. No busy-wait.
                val read = recorder.read(frame, 0, minOf(frame.size, MAX_BYTES - audio.size()), AudioRecord.READ_NON_BLOCKING)
                if (read < 0) return@withContext null
                if (read == 0) {
                    delay(FRAME_MS / 2L)
                    continue
                }
                // A PCM16 stream returns complete samples.
                if (read % 2 != 0) return@withContext null
                audio.write(frame, 0, read)
            }
            if (!isActive || hold.cancelled || !inForeground()) return@withContext ByteArray(0)
            // A tap/accidental short hold isn't a question. Never submit a
            // silent (muted vendor HAL) capture to Whisper either.
            val pcm = audio.toByteArray()
            if (pcm.size < RATE * 2 * 300 / 1000 || !pcmHasSignal(pcm)) ByteArray(0) else pcm
        } catch (e: CancellationException) {
            throw e
        } catch (e: RuntimeException) {
            Log.w(TAG, "manual microphone capture failed", e)
            null
        } finally {
            releaseRecorder(recorder)
        }
    }

    /** What was said, from its first word to a pause; empty when nothing was
     * said in time; null when the microphone can't be had. */
    @SuppressLint("MissingPermission") // asked for when Bitty opens (BittyActivity)
    private suspend fun record(): ByteArray? = withContext(Dispatchers.IO) {
        val minimum = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        if (minimum <= 0) {
            Log.w(TAG, "unsupported 16 kHz microphone format: $minimum")
            return@withContext null
        }
        val buffer = maxOf(minimum, FRAME_BYTES * 16)
        // Xiaomi and other vendor ROMs may reject VOICE_RECOGNITION while MIC works.
        val recorder = sequenceOf(MediaRecorder.AudioSource.VOICE_RECOGNITION, MediaRecorder.AudioSource.MIC)
            .mapNotNull { source -> startedRecorder(source, buffer) }.firstOrNull() ?: return@withContext null
        val vad = try {
            VadWebRTC(
                sampleRate = SampleRate.SAMPLE_RATE_16K,
                frameSize = FrameSize.FRAME_SIZE_320,
                mode = Mode.AGGRESSIVE,
                silenceDurationMs = SILENCE_MS,
                speechDurationMs = SPEECH_MS,
            )
        } catch (e: RuntimeException) {
            Log.w(TAG, "voice detector unavailable", e)
            releaseRecorder(recorder)
            return@withContext null
        } catch (e: LinkageError) {
            Log.w(TAG, "voice detector library unavailable", e)
            releaseRecorder(recorder)
            return@withContext null
        }
        val speech = ByteArrayOutputStream()
        // the moment before the voice was detected, so the first word is whole
        val before = ArrayDeque<ByteArray>()
        var voicedFrames = 0
        try {
            val frame = ByteArray(FRAME_BYTES)
            var frames = 0
            while (isActive && !stopped) {
                var filled = 0
                while (filled < frame.size && isActive && !stopped) {
                    val read = recorder.read(frame, filled, frame.size - filled)
                    if (read <= 0) {
                        Log.w(TAG, "microphone read failed: $read")
                        return@withContext null
                    }
                    filled += read
                }
                if (filled != frame.size) break
                frames++
                val voiced = vad.isSpeech(frame)
                if (voiced) voicedFrames++
                if (!heardSpeech) {
                    before.addLast(frame.copyOf())
                    if (before.size > PREROLL_FRAMES) before.removeFirst()
                    if (voiced) {
                        heardSpeech = true
                        before.forEach(speech::write)
                        before.clear()
                    } else if (frames * FRAME_MS > WAIT_MS) {
                        break
                    }
                } else {
                    speech.write(frame)
                    // the detector says silence only once it has lasted SILENCE_MS
                    if (!voiced || speech.size() >= MAX_BYTES) break
                }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: RuntimeException) {
            Log.w(TAG, "microphone capture failed", e)
            return@withContext null
        } finally {
            releaseRecorder(recorder)
            runCatching { vad.close() }
        }
        // a moment's noise taken for a voice isn't worth asking about: Whisper
        // makes words up for it
        if (heardSpeech && voicedFrames * FRAME_MS >= MIN_SPEECH_MS) speech.toByteArray() else ByteArray(0)
    }


    @SuppressLint("MissingPermission") // gated by Bitty before listening
    private fun startedRecorder(source: Int, buffer: Int): AudioRecord? {
        var recorder: AudioRecord? = null
        try {
            val candidate = AudioRecord(source, RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, buffer)
            recorder = candidate
            if (candidate.state == AudioRecord.STATE_INITIALIZED) {
                candidate.startRecording()
                if (candidate.recordingState == AudioRecord.RECORDSTATE_RECORDING) {
                    Log.i(TAG, "recording from Android audio source $source")
                    return candidate
                }
            }
        } catch (e: RuntimeException) {
            Log.w(TAG, "audio source $source couldn't start", e)
        }
        recorder?.let(::releaseRecorder)
        return null
    }

    private fun releaseRecorder(recorder: AudioRecord) {
        runCatching { if (recorder.recordingState == AudioRecord.RECORDSTATE_RECORDING) recorder.stop() }
        runCatching { recorder.release() }
    }

    /** What the worker hears in `pcm` (16 kHz mono 16-bit), recorded
     * elsewhere; null when it can't be asked. */
    suspend fun hear(pcm: ByteArray): Heard.Words? {
        val where = home() ?: return null
        return try {
            hear(where, pcm.copyOf(minOf(pcm.size, MAX_BYTES)))
        } catch (e: IOException) {
            Log.w(TAG, "the worker didn't hear it", e)
            onFailed()
            null
        }
    }

    /** A deliberate clip already captured: refuse to send it to another
     * home if pairing changed in the meantime. */
    internal suspend fun hearDraft(expected: Credentials.Home, pcm: ByteArray): Heard.Words? {
        if (home() != expected) return null
        return try {
            hear(expected, pcm)
        } catch (e: IOException) {
            Log.w(TAG, "manual speech recognition failed", e)
            onFailed()
            null
        } catch (e: CancellationException) {
            throw e
        } catch (e: RuntimeException) {
            Log.w(TAG, "invalid manual speech response", e)
            onFailed()
            null
        }
    }

    /** What was said, and the language it was heard in (a worker from before
     * it said, none). */
    private suspend fun hear(home: Credentials.Home, pcm: ByteArray): Heard.Words {
        val request = Request.Builder()
            .url(home.url.resolve("v1/voice/hear")!!)
            .header("Authorization", "Bearer ${home.key}")
            .post(pcm.toRequestBody(PCM))
            .build()
        // a worker busy with the night's transcripts answers late or never: the
        // watch's own ears take over well before the user gives up waiting
        val call = http.newCall(request).apply { timeout().timeout(HEAR_S, TimeUnit.SECONDS) }
        return call.await { response ->
            if (!response.isSuccessful) throw IOException("Bitty's server answered ${response.code}")
            val answer = Json.parseToJsonElement(response.body.string()).jsonObject
            Heard.Words(answer["text"]!!.jsonPrimitive.content.trim(), answer["language"]?.jsonPrimitive?.contentOrNull)
        }
    }

    private companion object {
        const val TAG = "BittyWorkerEars"
        const val RATE = 16_000
        const val FRAME_MS = 20
        const val FRAME_BYTES = RATE / 1000 * FRAME_MS * 2
        const val PREROLL_FRAMES = 15
        const val SPEECH_MS = 200

        /** less voice than this in all, and nothing was said */
        const val MIN_SPEECH_MS = 400
        const val SILENCE_MS = 800

        /** how long to wait for the user to start */
        const val WAIT_MS = 7_000

        /** the most the worker takes at once: 30 s */
        const val MAX_BYTES = RATE * 2 * 30

        /** how long the worker may take to hear it, its 30 s at most included */
        const val HEAR_S = 25L
        val PCM = "audio/L16; rate=16000".toMediaType()
    }
}

/** Avoid sending all-zero/near-zero PCM from an unusable microphone. */
internal fun pcmHasSignal(pcm: ByteArray): Boolean {
    var loud = 0
    for (i in 0 until pcm.size - 1 step 2) {
        val value = ((pcm[i].toInt() and 0xff) or (pcm[i + 1].toInt() shl 8)).toShort().toInt()
        if (kotlin.math.abs(value) >= 180 && ++loud >= 100) return true
    }
    return false
}
