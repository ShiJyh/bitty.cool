package cool.bitty.watch.voice

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.withTimeoutOrNull
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.util.Log
import cool.bitty.watch.Language
import java.util.Locale
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlin.coroutines.resume

/** What came of listening. */
sealed interface Heard {
    /** `language`: what it was said in (Whisper's code), when the ears could tell */
    data class Words(val text: String, val language: String? = null) : Heard

    /** Silence, or nothing it could make out. */
    data object Nothing : Heard

    data class Failed(val error: Int) : Heard

    companion object {
        const val SERVER_UNAVAILABLE = -100
        const val NO_RECOGNIZER = -101
    }
}

/** What Bitty hears with: the watch's own recognizer ([Listener]) or the worker
 * ([WorkerListener]). Use it from the main thread. */
interface Ears {
    val available: Boolean

    /** Whether speech has begun in this listen. */
    val speaking: Boolean

    /** Listens until a pause; `onPartial` gets what's heard so far, when the
     * ears can tell before the end. */
    suspend fun listen(onPartial: (String) -> Unit): Heard

    /** Stops listening and keeps what was heard. */
    fun stop()
}

/** The watch's own speech recognition, in English and the user's second
 * language ([listen]). Use it from the main thread. */
class Listener(private val context: Context, private val second: () -> Language? = { null }) : Ears {
    override val available: Boolean get() = try {
        SpeechRecognizer.isRecognitionAvailable(context) || SpeechRecognizer.isOnDeviceRecognitionAvailable(context)
    } catch (e: RuntimeException) {
        Log.w(TAG, "cannot query speech recognition service", e)
        false
    }

    private var recognizer: SpeechRecognizer? = null

    /** Whether speech has begun in this listen, a partial result or not. */
    override var speaking = false
        private set

    /**
     * Listens until a pause, passing on what it hears so far, in English:
     * the watch's own English when its language is one, else US English. With
     * a second language: Hindi is heard as India's Hindi, which hears Hindi and
     * English mixed; another, in English with the recognizer let to switch to
     * it. A recognizer without the language listens in the watch's own.
     */
    override suspend fun listen(onPartial: (String) -> Unit): Heard {
        if (!available) return Heard.Failed(Heard.NO_RECOGNIZER)
        val heard = withTimeoutOrNull(25_000L) { listen(english = true, onPartial) }
            ?: Heard.Failed(SpeechRecognizer.ERROR_NETWORK_TIMEOUT)
        val noLanguage = heard is Heard.Failed && heard.error in setOf(
            SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED,
            SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE,
        )
        return if (noLanguage && second()?.code != "zh") {
            withTimeoutOrNull(25_000L) { listen(english = false, onPartial) }
                ?: Heard.Failed(SpeechRecognizer.ERROR_NETWORK_TIMEOUT)
        } else heard
    }

    private suspend fun listen(english: Boolean, onPartial: (String) -> Unit): Heard = suspendCancellableCoroutine { continuation ->
        val recognizer = try {
            // Prefer the vendor's on-device recognizer for Mandarin when present.
            if (second()?.code == "zh" && SpeechRecognizer.isOnDeviceRecognitionAvailable(context))
                SpeechRecognizer.createOnDeviceSpeechRecognizer(context)
            else if (SpeechRecognizer.isRecognitionAvailable(context))
                SpeechRecognizer.createSpeechRecognizer(context)
            else SpeechRecognizer.createOnDeviceSpeechRecognizer(context)
        } catch (e: RuntimeException) {
            Log.w(TAG, "cannot create speech recognizer", e)
            continuation.resume(Heard.Failed(Heard.NO_RECOGNIZER))
            return@suspendCancellableCoroutine
        }
        this.recognizer = recognizer
        speaking = false
        val finished = AtomicBoolean(false)
        fun finish(heard: Heard) {
            if (!finished.compareAndSet(false, true)) return
            fun clean() {
                runCatching { recognizer.destroy() }
                if (this.recognizer === recognizer) this.recognizer = null
                if (continuation.isActive) continuation.resume(heard)
            }
            if (Looper.myLooper() == Looper.getMainLooper()) clean() else Handler(Looper.getMainLooper()).post { clean() }
        }
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            .putExtra(RecognizerIntent.EXTRA_CALLING_PACKAGE, context.packageName)
        val other = second()
        if (english) intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, if (other?.code in setOf("hi", "zh")) other!!.listenAs else englishTag())
        // Chinese ROM recognizers often do not implement Google's mixed-language extras.
        if (other != null && other.code !in setOf("hi", "zh")) {
            intent.putExtra(RecognizerIntent.EXTRA_ENABLE_LANGUAGE_DETECTION, true)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE_DETECTION_ALLOWED_LANGUAGES, arrayListOf(englishTag(), other.listenAs))
                .putExtra(RecognizerIntent.EXTRA_ENABLE_LANGUAGE_SWITCH, RecognizerIntent.LANGUAGE_SWITCH_BALANCED)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE_SWITCH_ALLOWED_LANGUAGES, arrayListOf(englishTag(), other.listenAs))
        }
        // the language it detected, when it was let to (a second language but Hindi)
        var detected: String? = null
        recognizer.setRecognitionListener(object : RecognitionListener {
            override fun onPartialResults(partialResults: Bundle) {
                best(partialResults)?.let(onPartial)
            }

            override fun onResults(results: Bundle) {
                val words = best(results)
                Log.i(TAG, "heard ${words?.length ?: 0} characters")
                // the language it heard, when it detected one; never the one it
                // was asked to listen in (India's Hindi hears English too)
                val language = detected?.substringBefore('-')
                finish(words?.let { Heard.Words(it, language) } ?: Heard.Nothing)
            }

            override fun onError(error: Int) {
                Log.i(TAG, "recognition error $error")
                val silent = error == SpeechRecognizer.ERROR_NO_MATCH || error == SpeechRecognizer.ERROR_SPEECH_TIMEOUT
                finish(if (silent) Heard.Nothing else Heard.Failed(error))
            }

            override fun onReadyForSpeech(params: Bundle?) {
                Log.i(TAG, "ready for speech")
            }

            override fun onBeginningOfSpeech() {
                Log.i(TAG, "speech began")
                speaking = true
            }

            override fun onRmsChanged(rmsdB: Float) = Unit

            override fun onBufferReceived(buffer: ByteArray?) = Unit

            override fun onEndOfSpeech() = Unit

            override fun onEvent(eventType: Int, params: Bundle?) = Unit

            override fun onLanguageDetection(results: Bundle) {
                detected = results.getString(SpeechRecognizer.DETECTED_LANGUAGE)
            }
        })
        continuation.invokeOnCancellation { finish(Heard.Nothing) }
        try {
            if (continuation.isActive) recognizer.startListening(intent)
        } catch (e: RuntimeException) {
            Log.w(TAG, "cannot start speech recognizer", e)
            finish(Heard.Failed(SpeechRecognizer.ERROR_CLIENT))
        }
    }

    override fun stop() {
        runCatching { recognizer?.stopListening() }.onFailure { Log.w(TAG, "cannot stop recognizer", it) }
    }

    private fun best(results: Bundle): String? =
        results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.takeIf { it.isNotBlank() }

    private companion object {
        const val TAG = "BittyListener"
    }
}

/** The watch's own English (en-GB, en-AU…) when its language is English, else US English. */
internal fun englishTag(locale: Locale = Locale.getDefault()): String =
    if (locale.language == "en" && locale.country.isNotEmpty()) locale.toLanguageTag() else "en-US"
