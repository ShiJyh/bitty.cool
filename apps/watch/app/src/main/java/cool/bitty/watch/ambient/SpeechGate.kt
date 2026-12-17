package cool.bitty.watch.ambient

import android.content.res.AssetManager
import android.util.Log
import com.k2fsa.sherpa.onnx.SileroVadModelConfig
import com.k2fsa.sherpa.onnx.Vad
import com.k2fsa.sherpa.onnx.VadModelConfig
import com.konovalov.vad.webrtc.VadWebRTC
import com.konovalov.vad.webrtc.config.FrameSize
import com.konovalov.vad.webrtc.config.Mode
import com.konovalov.vad.webrtc.config.SampleRate
import java.io.Closeable

/**
 * Whether a chunk of the background microphone holds a voice: Silero's
 * detector (sherpa-onnx, `assets/vad`), the one the worker drops non-speech
 * with. On the user's own recordings WebRTC's detector took 90-97% of the
 * day for speech (fans, traffic, a room's hum), so nearly everything was
 * encoded, sent and transcribed; Silero heard speech in about 40% of it and
 * kept all of that. WebRTC's stands in if Silero won't load. 16 kHz mono
 * 16-bit PCM; use it from one thread.
 */
internal class SpeechGate(assets: AssetManager) : Closeable {
    private val silero: Vad? = try {
        Vad(
            assets,
            VadModelConfig(
                sileroVadModelConfig = SileroVadModelConfig(model = "vad/silero_vad.onnx", windowSize = WINDOW),
                sampleRate = RATE,
                numThreads = 1,
            ),
        )
    } catch (e: Throwable) {
        Log.w(TAG, "no Silero; WebRTC's detector hears instead", e)
        null
    }
    private val webrtc = if (silero == null) {
        VadWebRTC(SampleRate.SAMPLE_RATE_16K, FrameSize.FRAME_SIZE_320, Mode.NORMAL, 100, 300)
    } else {
        null
    }

    // Silero takes whole windows: what's left of a chunk waits for the next
    private val window = FloatArray(WINDOW)
    private var filled = 0
    private val frame = ByteArray(WEBRTC_FRAME_BYTES)

    /** Whether `length` bytes of `pcm` hold a voice anywhere. */
    fun voiced(pcm: ByteArray, length: Int): Boolean {
        val gate = silero ?: return webrtcVoiced(pcm, length)
        var voiced = false
        for (i in 0 until length / 2) {
            window[filled++] = ((pcm[2 * i].toInt() and 0xff) or (pcm[2 * i + 1].toInt() shl 8)) / 32768f
            if (filled == WINDOW) {
                if (gate.compute(window) >= THRESHOLD) voiced = true
                filled = 0
            }
        }
        return voiced
    }

    private fun webrtcVoiced(pcm: ByteArray, length: Int): Boolean {
        var voiced = false
        for (at in 0 until length - length % WEBRTC_FRAME_BYTES step WEBRTC_FRAME_BYTES) {
            System.arraycopy(pcm, at, frame, 0, WEBRTC_FRAME_BYTES)
            if (webrtc!!.isSpeech(frame)) voiced = true
        }
        return voiced
    }

    override fun close() {
        silero?.release()
        webrtc?.close()
    }

    private companion object {
        const val TAG = "BittyAmbient"
        const val RATE = 16_000
        const val WINDOW = 512 // 32 ms, Silero's
        const val THRESHOLD = 0.5f
        const val WEBRTC_FRAME_BYTES = 640 // 20 ms
    }
}
