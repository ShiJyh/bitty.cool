package cool.bitty.watch.ambient

import android.annotation.SuppressLint
import android.content.res.AssetManager
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaCodec
import android.media.MediaFormat
import android.media.MediaMuxer
import android.media.MediaRecorder
import android.os.SystemClock
import android.util.Log
import cool.bitty.watch.wake.Utterances
import cool.bitty.watch.wake.WakeWords
import java.io.File
import java.nio.ByteBuffer
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Deferred

/** Listening for her name in the background ([WakeWords]): `names` to hear;
 * `heardName` when the spotter hears one, and `said` with what was said around
 * it once the speaker pauses, 16 kHz mono 16-bit PCM, the speaker's own from
 * the byte given on (her name, without what others said before it). Both on
 * the recorder's thread. */
internal class Wake(
    val assets: AssetManager,
    val names: List<String>,
    val heardName: () -> Unit,
    val said: (ByteArray, Int) -> Unit,
)

/**
 * The microphone in the background, kept as pieces only while someone talks
 * (when `keep`: Listen all day), and heard for her name (with `wake`):
 * its [SpeechGate] hears each 200 ms of it, a piece starts at the
 * first voice (with the [Pieces.LEAD_MS] before it, so the first word is
 * whole), and ends after [Pieces.QUIET_MS] without one, or at
 * [Pieces.LONGEST_MS]. A piece
 * is Opus in Ogg, named for when it starts (epoch ms), so home places what's
 * in it in the day whatever its length; it's written to `<name>.part` and
 * renamed once it's whole, so nothing sends one still being written.
 * [done] hears of each, on this recorder's thread.
 *
 * Recording all day is most of what Bitty costs the battery, and quiet is
 * most of a day: then nothing is encoded or sent, and the microphone is read
 * [CHUNK_MS] at a time. Whether a chunk holds a voice is [SpeechGate]'s call.
 */
internal class Recorder(
    private val assets: AssetManager,
    private val dir: File,
    val keep: Boolean,
    val wake: Wake?,
    private val done: (File) -> Unit,
) {
    private val stopped = CompletableDeferred<Unit>()
    private val freed = CompletableDeferred<Unit>()

    /** Completes once the microphone has stopped and the last piece is kept:
     * after [stop], when the microphone broke off by itself, or when it never
     * started. */
    val ended: Deferred<Unit> get() = stopped

    /** Completes once the microphone is let go, before the last piece is
     * finished: another may be opened then. */
    val micFreed: Deferred<Unit> get() = freed

    @Volatile
    private var mic: AudioRecord? = null

    @Volatile
    private var stopping = false

    /** Starts listening; false when the microphone can't be had (and this
     * recorder has [ended]). It takes a moment: not on the main thread. */
    fun start(): Boolean = open().also { started ->
        if (!started) {
            freed.complete(Unit)
            stopped.complete(Unit)
        }
    }

    @SuppressLint("MissingPermission") // asked for when Bitty opens (BittyActivity)
    private fun open(): Boolean {
        val minimum = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        if (minimum <= 0) return false
        val record = try {
            AudioRecord(
                MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT, maxOf(minimum, CHUNK_BYTES * 4),
            )
        } catch (e: RuntimeException) {
            Log.w(TAG, "no microphone", e)
            return false
        }
        if (record.state != AudioRecord.STATE_INITIALIZED) {
            record.release()
            return false
        }
        try {
            record.startRecording()
        } catch (e: IllegalStateException) {
            Log.w(TAG, "the microphone didn't start", e)
        }
        if (record.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
            record.release()
            return false
        }
        mic = record
        Thread({ run(record) }, "bitty-recorder").start()
        return true
    }

    /** Stops the microphone at once; the piece being kept is finished on
     * this recorder's thread ([ended]). */
    fun stop() {
        stopping = true
        try {
            mic?.stop() // a read waiting on it returns
        } catch (_: IllegalStateException) {
            // never started
        }
    }

    private fun run(record: AudioRecord) {
        var made: SpeechGate? = null
        var listening: WakeWords? = null
        try {
            val gate = SpeechGate(assets).also { made = it }
            val spotter = wake?.let(::spotter).also { listening = it }
            val pieces = Pieces()
            val utterances = Utterances()
            val chunk = ByteArray(CHUNK_BYTES)
            while (!stopping) {
                val read = record.read(chunk, 0, chunk.size)
                if (read < 0) {
                    Log.w(TAG, "the microphone failed: $read")
                    break
                }
                if (read < FRAME_BYTES) continue
                val usable = read - read % FRAME_BYTES
                val voiced = gate.voiced(chunk, usable)
                Counts.heard(voiced)
                val heard = chunk.copyOf(usable)
                if (keep) {
                    when (val change = pieces.heard(heard, voiced, System.currentTimeMillis())) {
                        is Pieces.Change.Begin -> begin(change, pieces)
                        Pieces.Change.End -> end()
                        is Pieces.Change.Next -> {
                            end()
                            begin(Pieces.Change.Begin(change.at, emptyList()), pieces)
                        }
                        null -> Unit
                    }
                    piece?.write(chunk, usable)
                    if (piece != null) Counts.kept()
                }
                if (spotter != null) {
                    val step = utterances.heard(heard, voiced)
                    Counts.spotted(step.listen.size)
                    for (part in step.listen) {
                        if (!spotter.heard(part)) continue
                        utterances.name()
                        Counts.fired()
                        Log.i(TAG, "her name: the spotter heard it")
                        wake!!.heardName()
                        break
                    }
                    if (step.ended) spotter.reset()
                    step.said?.let { wake!!.said(it, step.fromName) }
                }
            }
        } catch (e: Throwable) {
            // on this thread of its own, anything uncaught would end the app,
            // a detector's native library that won't load among it
            Log.w(TAG, "the microphone broke off", e)
        } finally {
            try {
                record.release()
                freed.complete(Unit)
                end()
            } finally {
                made?.close()
                listening?.close()
                stopped.complete(Unit)
            }
        }
    }

    private var piece: Piece? = null

    /** The spotter for her names; null, and logged, when it can't be had. */
    private fun spotter(wake: Wake): WakeWords? = try {
        WakeWords(wake.assets, wake.names)
    } catch (e: Throwable) {
        // a native library or the model that won't load: no one's name, but the day's still kept
        Log.w(TAG, "can't listen for her name", e)
        null
    }

    /** when a piece may be tried again, after one that wouldn't open (uptime ms) */
    private var retryAt = 0L

    /** A piece that won't open (no encoder, no room) is let go: a voice
     * [RETRY_MS] later tries again. */
    private fun begin(change: Pieces.Change.Begin, pieces: Pieces) {
        val started = if (SystemClock.uptimeMillis() >= retryAt) Piece.open(dir.resolve("${change.at}.ogg")) else null
        if (started == null) {
            if (SystemClock.uptimeMillis() >= retryAt) retryAt = SystemClock.uptimeMillis() + RETRY_MS
            pieces.lost()
            return
        }
        piece = started
        change.lead.forEach { started.write(it, it.size) }
    }

    /** Ends the piece being kept, if any; one that won't end cleanly keeps
     * what was written of it. */
    private fun end() {
        val finished = piece ?: return
        piece = null
        try {
            finished.close()?.let(done)
        } catch (e: Exception) {
            Log.w(TAG, "a piece didn't close", e)
        }
    }

    /** One piece being written: Opus in Ogg, through the platform's encoder and muxer. */
    private class Piece private constructor(
        private val file: File,
        private val part: File,
        private val codec: MediaCodec,
        private val muxer: MediaMuxer,
    ) {
        private val info = MediaCodec.BufferInfo()
        private var track = -1
        private var config: ByteArray? = null
        private var samples = 0L

        fun write(pcm: ByteArray, length: Int) {
            var offset = 0
            var waits = 0
            while (offset < length) {
                val index = codec.dequeueInputBuffer(WAIT_US)
                if (index < 0) {
                    // an encoder that never takes more would hold the microphone for ever
                    check(++waits <= END_WAITS) { "the encoder took no more" }
                    drain()
                    continue
                }
                waits = 0
                val buffer = codec.getInputBuffer(index)!!
                val count = minOf(buffer.remaining(), length - offset) and 1.inv()
                buffer.put(pcm, offset, count)
                codec.queueInputBuffer(index, 0, count, samples * 1_000_000 / RATE, 0)
                samples += count / 2
                offset += count
            }
            drain()
        }

        /** Ends the piece: the file, when anything was kept. */
        fun close(): File? {
            val written = try {
                var index = codec.dequeueInputBuffer(WAIT_US)
                var waits = 0
                while (index < 0) {
                    check(++waits <= END_WAITS) { "the encoder took no more" }
                    drain()
                    index = codec.dequeueInputBuffer(WAIT_US)
                }
                codec.queueInputBuffer(index, 0, 0, samples * 1_000_000 / RATE, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
                drain(toEnd = true)
                if (track >= 0) muxer.stop()
                track >= 0
            } catch (e: Exception) {
                // what was written stands: Ogg is written as it goes
                Log.w(TAG, "a piece broke off", e)
                part.length() > MIN_BYTES
            } finally {
                try {
                    codec.release()
                } finally {
                    muxer.release()
                }
            }
            if (written && part.renameTo(file)) return file
            part.delete()
            return null
        }

        private fun drain(toEnd: Boolean = false) {
            var waits = 0
            while (true) {
                val index = codec.dequeueOutputBuffer(info, if (toEnd) WAIT_US else 0)
                when {
                    index == MediaCodec.INFO_TRY_AGAIN_LATER -> if (!toEnd || ++waits > END_WAITS) return
                    index >= 0 -> {
                        val buffer = codec.getOutputBuffer(index)!!
                        if (info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG != 0) {
                            config = ByteArray(info.size).also { buffer.position(info.offset); buffer.get(it) }
                        } else if (info.size > 0) {
                            if (track < 0) begin()
                            muxer.writeSampleData(track, buffer, info)
                        }
                        codec.releaseOutputBuffer(index, false)
                        if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) return
                    }
                }
            }
        }

        /** The muxer starts with the first frame, once the encoder has said
         * its header (in the output format, or as a config buffer). */
        private fun begin() {
            val format = codec.outputFormat
            if (!format.containsKey("csd-0")) config?.let { format.setByteBuffer("csd-0", ByteBuffer.wrap(it)) }
            track = muxer.addTrack(format)
            muxer.start()
        }

        companion object {
            /** A piece to be written to `file`; null when the encoder or the file can't be had. */
            fun open(file: File): Piece? {
                val part = File(file.path + PART)
                var codec: MediaCodec? = null
                var muxer: MediaMuxer? = null
                return try {
                    codec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_AUDIO_OPUS)
                    val format = MediaFormat.createAudioFormat(MediaFormat.MIMETYPE_AUDIO_OPUS, RATE, 1).apply {
                        setInteger(MediaFormat.KEY_BIT_RATE, BIT_RATE)
                        setInteger(MediaFormat.KEY_COMPLEXITY, COMPLEXITY)
                        setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, CHUNK_BYTES)
                    }
                    codec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
                    codec.start()
                    muxer = MediaMuxer(part.path, MediaMuxer.OutputFormat.MUXER_OUTPUT_OGG)
                    Piece(file, part, codec, muxer)
                } catch (e: Exception) {
                    Log.w(TAG, "can't start a piece", e)
                    codec?.release()
                    muxer?.release()
                    part.delete()
                    null
                }
            }
        }
    }

    companion object {
        private const val TAG = "BittyAmbient"
        const val PART = ".part"
        const val RATE = 16_000
        private const val BIT_RATE = 24_000
        private const val COMPLEXITY = 3
        const val CHUNK_MS = 200
        private const val CHUNK_BYTES = RATE / 1000 * CHUNK_MS * 2
        private const val FRAME_BYTES = 640 // 20 ms: chunks are whole frames
        private const val WAIT_US = 20_000L
        private const val END_WAITS = 50
        private const val RETRY_MS = 5_000L

        /** less than this, and a piece cut short holds nothing worth sending */
        private const val MIN_BYTES = 4_096L
    }
}

/**
 * When pieces begin and end, from what the voice detector hears in each
 * chunk: a piece begins at the first voice, with the last [LEAD_MS] before
 * it; ends once there's been none for [QUIET_MS]; and one that reaches
 * [LONGEST_MS] makes way for the next. Plain so it's tested on the JVM.
 */
internal class Pieces {
    sealed interface Change {
        /** a piece begins at `at` (epoch ms), with `lead`, the chunks heard before the voice */
        data class Begin(val at: Long, val lead: List<ByteArray>) : Change

        data object End : Change

        /** the piece is long enough: the next begins at `at`, with this chunk */
        data class Next(val at: Long) : Change
    }

    private val lead = ArrayDeque<ByteArray>()
    private var began: Long? = null
    private var lastVoice = 0L

    /** The piece that began couldn't be kept: back to waiting for a voice. */
    fun lost() {
        began = null
    }

    /** A chunk heard, ending at `now`; `voiced` when the detector heard a voice in it.
     * What changes, if anything; the chunk belongs to the piece after it. */
    fun heard(chunk: ByteArray, voiced: Boolean, now: Long): Change? {
        val start = began
        if (start == null) {
            if (!voiced) {
                lead.addLast(chunk)
                if (lead.size > LEAD_CHUNKS) lead.removeFirst()
                return null
            }
            lastVoice = now
            val chunks = lead.toList()
            lead.clear()
            // the piece starts where its first chunk does
            val at = now - (chunks.size + 1) * Recorder.CHUNK_MS
            began = at
            return Change.Begin(at, chunks)
        }
        if (voiced) lastVoice = now
        if (now - lastVoice >= QUIET_MS) {
            began = null
            lead.addLast(chunk)
            return Change.End
        }
        // this chunk began at `at`: the piece so far has the length it may
        val at = now - Recorder.CHUNK_MS
        if (at - start >= LONGEST_MS) {
            began = at
            return Change.Next(at)
        }
        return null
    }

    companion object {
        const val LEAD_MS = 1_000
        const val QUIET_MS = 30_000L
        const val LONGEST_MS = 10 * 60 * 1000L
        private const val LEAD_CHUNKS = LEAD_MS / Recorder.CHUNK_MS
    }
}
