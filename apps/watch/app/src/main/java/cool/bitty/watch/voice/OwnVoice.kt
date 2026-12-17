package cool.bitty.watch.voice

import android.content.Context
import android.util.Log
import com.k2fsa.sherpa.onnx.SpeakerEmbeddingExtractor
import com.k2fsa.sherpa.onnx.SpeakerEmbeddingExtractorConfig
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.io.IOException
import kotlin.math.sqrt

/**
 * The user's own voice, learned on this watch, so Bitty answers only them
 * when she's called by name or overhears a follow-up (Settings, Only my
 * voice). A voice print is made on the watch (sherpa-onnx's speaker
 * embedding, `assets/voice`) from a few sentences the user reads to it, and
 * kept in the app's own files only: it never leaves the watch, and the app is
 * excluded from backups. Each clip that may be for her is printed the same
 * way and compared with it. The model is loaded only to learn or check, and
 * let go after: the watch is short of memory.
 */
class OwnVoice(private val context: Context) {
    private val file = file(context)

    /** Whether `pcm` (16 kHz mono 16-bit) is surely the user's voice: false
     * when it isn't learned, can't be told (too short, the model won't load)
     * or is someone else's. */
    fun isUser(pcm: ByteArray): Boolean {
        val learned = read() ?: return false
        if (pcm.size < MIN_BYTES) return false
        val heard = withModel { embed(it, pcm) } ?: return false
        if (heard.size != learned.size) return false
        val similarity = heard.indices.sumOf { (heard[it] * learned[it]).toDouble() }
        Log.i(TAG, "own voice: %.2f".format(similarity))
        return similarity >= SAME
    }

    /** Learns the user's voice from `clips` they read; false when it couldn't. */
    fun learn(clips: List<ByteArray>): Boolean {
        val prints = withModel { model -> clips.filter { it.size >= MIN_BYTES }.mapNotNull { embed(model, it) } }
        if (prints.isNullOrEmpty() || prints.size < clips.size) return false
        val mean = FloatArray(prints[0].size) { i -> prints.sumOf { it[i].toDouble() }.toFloat() / prints.size }
        return try {
            write(unit(mean))
            true
        } catch (e: IOException) {
            Log.w(TAG, "couldn't keep the voice print", e)
            false
        }
    }

    fun forget() {
        file.delete()
    }

    private fun <T> withModel(use: (SpeakerEmbeddingExtractor) -> T): T? {
        val model = try {
            SpeakerEmbeddingExtractor(context.assets, SpeakerEmbeddingExtractorConfig(MODEL, 1, false, "cpu"))
        } catch (e: Throwable) {
            Log.w(TAG, "no voice model", e)
            return null
        }
        return try {
            use(model)
        } finally {
            model.release()
        }
    }

    private fun embed(model: SpeakerEmbeddingExtractor, pcm: ByteArray): FloatArray? {
        val stream = model.createStream()
        try {
            val samples = FloatArray(pcm.size / 2) { i ->
                ((pcm[2 * i].toInt() and 0xff) or (pcm[2 * i + 1].toInt() shl 8)) / 32768f
            }
            stream.acceptWaveform(samples, RATE)
            stream.inputFinished()
            if (!model.isReady(stream)) return null
            return unit(model.compute(stream))
        } finally {
            stream.release()
        }
    }

    /** The print as kept: the model it was made with (a print from another
     * isn't comparable, so it's as if none was learned), its length, its
     * values, unit length. */
    private fun read(): FloatArray? = try {
        DataInputStream(file.inputStream().buffered()).use { input ->
            if (input.readUTF() != MODEL) null else FloatArray(input.readInt()) { input.readFloat() }
        }
    } catch (_: IOException) {
        null
    }

    private fun write(print: FloatArray) {
        val partial = File(file.path + ".part")
        DataOutputStream(partial.outputStream().buffered()).use { out ->
            out.writeUTF(MODEL)
            out.writeInt(print.size)
            print.forEach(out::writeFloat)
        }
        if (!partial.renameTo(file)) throw IOException("couldn't keep it")
    }

    companion object {
        private const val TAG = "Bitty"
        private const val RATE = 16_000
        const val MODEL = "voice/wespeaker_en_voxceleb_CAM++.onnx"

        /** cosine similarity at or above which it's the user: on a week of the
         * user's recordings, a print from 8 of their lines kept 92% of 40 more
         * (4 s each, a call's length) and let in 7% of 56 from 10 other
         * voices; at 0.6, 68% and 5%. (WeSpeaker's CAM++, chosen over its
         * ResNet34: as good or better, and 0.8 s a check on a Pi core, not 2.7.) */
        const val SAME = 0.5

        /** a second of speech, at least, to tell a voice by */
        private const val MIN_BYTES = RATE * 2

        private fun file(context: Context) = context.filesDir.resolve("own_voice")

        fun learned(context: Context): Boolean = OwnVoice(context).read() != null

        private fun unit(v: FloatArray): FloatArray {
            val norm = sqrt(v.sumOf { (it * it).toDouble() }).toFloat()
            return if (norm == 0f) v else FloatArray(v.size) { v[it] / norm }
        }
    }
}
