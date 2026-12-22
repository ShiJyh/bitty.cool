package cool.bitty.watch.voice

import android.content.Context
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import cool.bitty.watch.Spoken
import android.speech.tts.Voice as TtsVoice
import android.util.Log
import java.util.Locale
import java.util.concurrent.ConcurrentHashMap
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.channels.ReceiveChannel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

/**
 * The watch's own text-to-speech: Bitty's voice. It speaks as an assistant
 * does (see [Speech]), in an English voice (see [bestVoice]; Settings can
 * pick another). The engine is a service of its
 * own, tens of MB: it's started for listening and speaking ([warm]) and let go
 * [IDLE_MS] after the last word, so a watch short of memory can have it back.
 * Use it from the main thread.
 */
class WatchVoice(
    context: Context,
    private val scope: CoroutineScope,
) {
    private val app = context.applicationContext
    private val focus = Speech.Focus(app)
    private var engine: Engine? = null
    private var idle: Job? = null
    private var speaking = 0
    private var utterances = 0

    private class Engine(val tts: TextToSpeech, val ready: CompletableDeferred<Boolean>) {
        /** utterances queued and not yet done, by id */
        val pending = ConcurrentHashMap<String, CompletableDeferred<Boolean>>()
    }

    private fun engine(): Engine = engine ?: run {
        val ready = CompletableDeferred<Boolean>()
        lateinit var started: Engine
        // its answer comes on the main thread, after this has returned
        val tts = TextToSpeech(app) { status ->
            val ok = status == TextToSpeech.SUCCESS
            ready.complete(ok)
        }
        tts.setAudioAttributes(Speech.ATTRIBUTES)
        started = Engine(tts, ready)
        tts.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(utteranceId: String) = Unit

            override fun onDone(utteranceId: String) = finish(utteranceId, true)

            override fun onStop(utteranceId: String, interrupted: Boolean) = finish(utteranceId, true)

            @Deprecated("Deprecated in Java")
            override fun onError(utteranceId: String) = finish(utteranceId, false)

            override fun onError(utteranceId: String, errorCode: Int) = finish(utteranceId, false)

            private fun finish(utteranceId: String, ok: Boolean) {
                started.pending.remove(utteranceId)?.complete(ok)
            }
        })
        started.also { engine = it }
    }

    private fun useVoice(tts: TextToSpeech, spoken: Spoken): Boolean {
        val voices = tts.voices.orEmpty()
        // a reply in the second language (or mixed with English) is said by
        // its voice, which says the English in it as its speakers do
        val other = spoken.second?.let { voiceFor(voices, it.code, spoken.watchVoice) }
        if (spoken.second?.code == "zh" && other == null) {
            // No Chinese voice: ask the vendor engine for Mandarin, not an English fallback.
            return tts.setLanguage(Locale.SIMPLIFIED_CHINESE) >= TextToSpeech.LANG_AVAILABLE
        }
        val best = other ?: bestVoice(voices, english(spoken.watchVoice)) ?: return false
        if (tts.voice?.name == best.name) return true
        val changed = tts.setVoice(best) == TextToSpeech.SUCCESS
        if (changed) Log.i(TAG, "speaking as ${best.name}")
        return changed
    }

    /** Starts the engine ahead of speaking, so the first words aren't kept
     * waiting for it: while Bitty listens. */
    fun warm() {
        engine()
        if (speaking == 0) releaseLater()
    }

    /** The voices Bitty can speak with, best first: Google's English network
     * voices ([offered]), or `language`'s. Empty when the engine doesn't start. */
    suspend fun voices(language: String = "en"): List<TtsVoice> {
        val engine = engine()
        if (speaking == 0) releaseLater()
        if (withTimeoutOrNull(START_MS) { engine.ready.await() } != true) return emptyList()
        val all = engine.tts.voices.orEmpty()
        return if (language == "en") offered(all) else offeredIn(all, language)
    }

    /**
     * Says each part as it arrives, one after another without a pause between
     * them, and returns when the last is said, once `parts` is closed: false
     * when the watch can't speak. Cancelled, it stops talking. An engine that
     * doesn't start or doesn't finish in time is let go, so nothing waits on
     * it for ever. `spoken` says in which language's voice.
     */
    suspend fun say(parts: ReceiveChannel<String>, spoken: Spoken): Boolean {
        idle?.cancel()
        speaking++
        val engine = engine()
        try {
            if (withTimeoutOrNull(START_MS) { engine.ready.await() } != true) {
                drop(engine) // tried afresh next time
                return false
            }
            if (!useVoice(engine.tts, spoken)) return false
            return focus.holding { speak(engine, parts) }
        } finally {
            // a say that was cut short may end after the next one began
            if (--speaking == 0) releaseLater()
        }
    }

    private suspend fun speak(engine: Engine, parts: ReceiveChannel<String>): Boolean {
        val queued = mutableListOf<Pair<String, CompletableDeferred<Boolean>>>()
        try {
            for (text in parts) {
                // its own id: a cut-short utterance's late callback must not end this one
                val id = "reply-${++utterances}"
                val done = CompletableDeferred<Boolean>().also { engine.pending[id] = it }
                // the first part ends whatever was being said; the rest follow it
                val mode = if (queued.isEmpty()) TextToSpeech.QUEUE_FLUSH else TextToSpeech.QUEUE_ADD
                if (engine.tts.speak(text, mode, null, id) != TextToSpeech.SUCCESS) {
                    engine.pending.remove(id)
                    done.complete(false)
                }
                queued += text to done
            }
            var ok = true
            for ((text, done) in queued) {
                val said = withTimeoutOrNull(timeToSay(text)) { done.await() }
                if (said == null) {
                    Log.w(TAG, "the speech engine didn't finish; starting it afresh next time")
                    drop(engine)
                    return false
                }
                ok = ok && said
            }
            return ok
        } finally {
            if (queued.any { !it.second.isCompleted }) withContext(NonCancellable) { engine.tts.stop() }
        }
    }

    private fun releaseLater() {
        idle?.cancel()
        idle = scope.launch {
            delay(IDLE_MS)
            engine?.let(::drop)
        }
    }

    private fun drop(dropped: Engine) {
        dropped.tts.shutdown()
        dropped.pending.values.forEach { it.complete(false) }
        if (engine === dropped) engine = null
    }

    private companion object {
        const val TAG = "BittyWatchVoice"
        const val IDLE_MS = 60_000L
        const val START_MS = 10_000L

        /** Long enough to say it at a slow pace, then some. */
        fun timeToSay(text: String): Long = 15_000L + text.length * 150L
    }
}

/**
 * Google's text-to-speech on the watch has two kinds of voice: "-local" ones
 * made on the watch by an old, robotic engine, and "-network" ones made by
 * Google's servers, which sound natural and fall back to the local voice when
 * the network is slow. Bitty speaks English for now: offered, the same few
 * accents whatever the watch's own language, as the worker's voices
 * are: American, British and Australian English, at most [PER_ACCENT] each.
 * A network voice works while the watch is online even when its offline
 * fallback isn't downloaded (the engine says "not installed"), so those count.
 */
internal fun offered(voices: Collection<TtsVoice>): List<TtsVoice> =
    ACCENTS.keys.flatMap { accent ->
        voices.filter { voice ->
            voice.isNetworkConnectionRequired && voice.locale.language == "en" && voice.locale.country == accent
        }.sortedBy { it.name }.take(PER_ACCENT)
    }

/** Each offered voice as Settings shows it: "British English 2", numbered
 * within its accent in the order offered. */
fun labels(offered: List<TtsVoice>): Map<String, String> =
    offered.groupBy { it.locale.country }.values.flatMap { accent ->
        accent.mapIndexed { n, voice -> voice.name to "${voiceLabel(voice.name)} ${n + 1}" }
    }.toMap()

private val ACCENTS = linkedMapOf("US" to "American English", "GB" to "British English", "AU" to "Australian English")
private const val PER_ACCENT = 2

/** A voice picked in Settings that Bitty still speaks with: one of [ACCENTS]'. */
fun english(voice: String?): String? =
    voice?.takeIf { name -> ACCENTS.keys.any { name.startsWith("en-${it.lowercase()}-") } }

/** The voice chosen in Settings while it's there; otherwise the first offered;
 * failing that (a watch without them), any network voice in English. */
internal fun bestVoice(voices: Collection<TtsVoice>, chosen: String?): TtsVoice? {
    val offered = offered(voices)
    return offered.firstOrNull { it.name == chosen }
        ?: offered.firstOrNull()
        ?: voices.filter { TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED !in it.features && it.locale.language == "en" }
            .maxWithOrNull(compareBy<TtsVoice> { it.isNetworkConnectionRequired }.thenBy { it.quality })
}

/** A second language's voices offered in Settings: its network ones, at
 * most [PER_ACCENT] for each country it's spoken in, as for English. */
internal fun offeredIn(voices: Collection<TtsVoice>, language: String): List<TtsVoice> =
    voices.filter { (it.isNetworkConnectionRequired || language == "zh") && it.locale.language == language && TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED !in it.features }
        .groupBy { it.locale.country }.values.flatMap { group ->
            if (language == "zh") group.sortedWith(compareBy<TtsVoice> { it.isNetworkConnectionRequired }.thenByDescending { it.quality }).take(PER_ACCENT)
            else group.sortedBy { it.name }.take(PER_ACCENT)
        }

/** The voice for a reply in `language`: the one picked while it's there;
 * else the first offered; else any of it that works. */
internal fun voiceFor(voices: Collection<TtsVoice>, language: String, picked: String?): TtsVoice? {
    val offered = offeredIn(voices, language)
    return offered.firstOrNull { it.name == picked }
        ?: offered.firstOrNull()
        ?: voices.filter { it.locale.language == language && TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED !in it.features }
            .maxByOrNull { it.quality }
}

/** A voice's accent, as Settings names it: en-gb-x-gba-network is "British English". */
fun voiceLabel(name: String): String {
    val tag = name.substringBefore("-x-")
    val country = tag.substringAfter("-", "").uppercase()
    // the accents are English's: es-US is Spanish (United States), not American English
    return ACCENTS[country].takeIf { tag.startsWith("en-") } ?: Locale.forLanguageTag(tag).getDisplayName(Locale.ENGLISH).ifBlank { tag }
}
