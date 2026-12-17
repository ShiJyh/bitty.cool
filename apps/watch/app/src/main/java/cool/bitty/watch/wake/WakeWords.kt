package cool.bitty.watch.wake

import android.content.res.AssetManager
import com.k2fsa.sherpa.onnx.FeatureConfig
import com.k2fsa.sherpa.onnx.KeywordSpotter
import com.k2fsa.sherpa.onnx.KeywordSpotterConfig
import com.k2fsa.sherpa.onnx.OnlineModelConfig
import com.k2fsa.sherpa.onnx.OnlineStream
import com.k2fsa.sherpa.onnx.OnlineTransducerModelConfig
import java.io.Closeable

/**
 * Her name, heard on the watch: sherpa-onnx's open-vocabulary keyword
 * spotter (a 3.3M-parameter streaming zipformer trained on GigaSpeech,
 * English, `assets/wake/`), which takes any words without training. It's
 * given speech only (see [Utterances]), 16 kHz mono 16-bit PCM. Loading it
 * takes a moment and some memory: make it on the recorder's thread, and use
 * it there only.
 */
class WakeWords(assets: AssetManager, names: List<String>) : Closeable {
    private val spotter = KeywordSpotter(
        assets,
        KeywordSpotterConfig(
            featConfig = FeatureConfig(sampleRate = RATE, featureDim = 80),
            modelConfig = OnlineModelConfig(
                transducer = OnlineTransducerModelConfig(
                    encoder = "$DIR/encoder.int8.onnx",
                    decoder = "$DIR/decoder.int8.onnx",
                    joiner = "$DIR/joiner.int8.onnx",
                ),
                tokens = "$DIR/tokens.txt",
                modelType = "zipformer2",
                numThreads = 1,
            ),
            keywordsFile = "$DIR/keywords.txt",
            // as tried on a week of the user's recordings, whole phrases fed
            // with their level raised: 11 of the 21 times they said her name
            // heard, and about 5 false starts an hour of recorded talk, which
            // the transcript then turns down (at 0.05: 12, but 35 an hour). A
            // name's sounds compete in the search, so it keeps more paths
            // than its default.
            maxActivePaths = 8,
            keywordsScore = 2.0f,
            keywordsThreshold = 0.25f,
        ),
    )

    // the names as the spotter takes them: their pieces, one keyword a line
    private val sounds = Wordpieces.parse(assets.open("$DIR/bpe.vocab").use { it.reader().readText() })
        .let { pieces -> names.flatMap(::soundsOf).map { pieces.split(it).joinToString(" ") }.toSet() }
    private val keywords = sounds.joinToString("/")
    private var stream: OnlineStream = spotter.createStream(keywords)
    private val samples = FloatArray(RATE)

    // the phrase's loudest so far: what's heard is raised to it (see [heard])
    private var peak = 0f

    /** Hears `length` bytes of `pcm`; true when her name was in them. A
     * phrase is raised so its loudest is at half scale, at most ten times:
     * her name said with the wrist down reaches the microphone quiet, and
     * raised, the spotter heard it more often (11 of 21 against 9). */
    fun heard(pcm: ByteArray, length: Int = pcm.size): Boolean {
        val count = length / 2
        val floats = if (count <= samples.size) samples else FloatArray(count)
        for (i in 0 until count) {
            val sample = (pcm[2 * i].toInt() and 0xff) or (pcm[2 * i + 1].toInt() shl 8)
            floats[i] = sample / 32768f
        }
        peak = maxOf(peak, loudest(floats, count))
        val gain = if (peak > 0f) minOf(MAX_GAIN, TARGET / peak) else 1f
        for (i in 0 until count) floats[i] = (floats[i] * gain).coerceIn(-1f, 1f)
        stream.acceptWaveform(if (floats.size == count) floats else floats.copyOf(count), RATE)
        var found = false
        while (spotter.isReady(stream)) {
            spotter.decode(stream)
            val result = spotter.getResult(stream)
            if (result.keyword.isBlank()) continue
            spotter.reset(stream)
            // the stream's keywords come on top of the model's keywords file:
            // only her names as they are now count
            if (Wordpieces.asSplit(result.tokens) in sounds) found = true
        }
        return found
    }

    /** The talk it was hearing is over: the next starts afresh. */
    fun reset() {
        peak = 0f
        stream.release()
        stream = spotter.createStream(keywords)
    }

    override fun close() {
        stream.release()
        spotter.release()
    }

    private companion object {
        const val DIR = "wake"
        const val RATE = 16_000
        // half scale leaves room for a louder word after the phrase's loudest
        // so far; ten times (20 dB) lifts a voice from a lowered arm without
        // lifting a quiet room's hiss into what the spotter takes for speech.
        // Tried on the user's recordings as one setting: 11 of 21 against 9.
        const val TARGET = 0.5f
        const val MAX_GAIN = 10f

        /** A chunk's loudest, but for its loudest thousandth (a click). */
        fun loudest(floats: FloatArray, count: Int): Float {
            val sorted = FloatArray(count) { kotlin.math.abs(floats[it]) }.apply { sort() }
            return if (count == 0) 0f else sorted[(count - 1 - count / 1000).coerceAtLeast(0)]
        }
    }
}
