package cool.bitty.watch

import java.util.Locale

/**
 * The languages Bitty speaks: English always, and a second the user may add
 * (a setting shared with the console). Each second language is one every
 * part can do: the worker hears it (Whisper) and says it (Kokoro, with
 * espeak-ng alone), and so does the watch (Google's recognizer and voices).
 * She answers in the language she was spoken to in, the two mixed when they
 * were mixed, with that language's voice. The codes match the server's
 * SECOND_LANGUAGES.
 */
data class Language(
    /** Whisper's code, as the server and the worker name it */
    val code: String,
    val name: String,
    /** what the watch's recognizer hears it as when the watch isn't set to
     * it: the country with the most speakers Google's recognizer offers it
     * for (Hindi's mixes in English as India speaks it) */
    private val country: String,
    /** the worker's voice for it unless one was picked: Kokoro's first
     * voice of it, whose id starts with the language's letter in Kokoro */
    val workerVoice: String,
    /** how Hermes is to write it: its own script, English words as they are */
    val written: String,
    /** said to try a voice of it */
    val hello: String,
) {
    /** The recognizer's language: the watch's own when it's set to this
     * language (es-MX rather than Spain's Spanish), else [country]'s. */
    val listenAs: String
        get() = Locale.getDefault().takeIf { it.language == code && it.country.isNotEmpty() }?.toLanguageTag() ?: "$code-$country"

    /** Whether `voice` is one of the worker's in this language: Kokoro's
     * ids start with their language's letter (h for Hindi, e for Spanish). */
    fun speaks(voice: String) = voice.firstOrNull() == workerVoice.first()
}

object Languages {
    val SECOND = listOf(
        Language(
            "hi", "Hindi", "IN", "hf_alpha", "Write the Hindi in Devanagari and English words in Latin letters.",
            "नमस्ते, मैं Bitty हूँ। क्या मैं ऐसे बोलूँ?",
        ),
        Language("es", "Spanish", "MX", "ef_dora", "", "Hola, soy Bitty. ¿Hablo así?"),
        Language("fr", "French", "FR", "ff_siwis", "", "Bonjour, je suis Bitty. Je parle comme ça ?"),
        Language("it", "Italian", "IT", "if_sara", "", "Ciao, sono Bitty. Parlo così?"),
        Language("pt", "Portuguese", "BR", "pf_dora", "", "Olá, eu sou a Bitty. Falo assim?"),
        Language("zh", "Chinese (Mandarin)", "CN", "zf_xiaobei", "Write Mandarin in Simplified Chinese, using concise wrist-friendly responses.", "你好，我是 Bitty。这个声音怎么样？"),
    )

    fun of(code: String?): Language? = SECOND.firstOrNull { it.code == code }

    /** A Chinese watch defaults to Mandarin even with an older server that has no zh setting. */
    fun effectiveSecond(configured: String?, locale: Locale = Locale.getDefault()): String? =
        configured ?: "zh".takeIf { locale.language == "zh" }

    /** What Hermes is told with each run when the user speaks a second
     * language: to answer in the language of what they said. */
    fun instructions(second: String?): String? {
        val language = of(second) ?: return null
        return "The user speaks English and ${language.name}. Answer in the language of this message: English if " +
            "it's in English, ${language.name} if it's in ${language.name}, and the two mixed the same way if they " +
            "mixed them. ${language.written}".trim()
    }

    /**
     * The language `text` was said or typed in, English or `second` (Whisper's
     * codes), for the voice of the reply: Hindi when the ears heard Hindi or
     * any of it is in Devanagari (mixed speech heard as English included);
     * with another language, what the ears said; else what `detect` makes of
     * the text; else English. `heardAs` is what the ears detected (the
     * worker's Whisper, or the watch recognizer's own detection), never just
     * the language the recognizer was asked to listen in.
     */
    // inline, so a detector that suspends can be given from a coroutine
    inline fun of(text: String, heardAs: String?, second: String?, detect: (String) -> String?): String {
        val language = of(second) ?: return "en"
        // Devanagari is Hindi, mixed speech heard as English included; the
        // worker's Whisper may also hear Hindi and write it in Latin letters
        if (language.code == "zh") return if (heardAs == "zh" || text.any { it in '\u3400'..'\u9fff' }) "zh" else if (heardAs == "en") "en" else if (detect(text) == "zh") "zh" else "en"
        if (language.code == "hi") return if (heardAs == "hi" || text.any { it in 'ऀ'..'ॿ' }) "hi" else "en"
        heardAs?.takeIf { it == "en" || it == language.code }?.let { return it }
        return if (detect(text) == language.code) language.code else "en"
    }
}

/** How one message is said, fixed when it starts: a change of settings
 * meanwhile (or the next question's language) doesn't switch voices midway. */
data class Spoken(
    /** the second language it's in; null for English */
    val second: Language?,
    /** the watch's voice picked for its language, if any */
    val watchVoice: String?,
    /** the worker's voice for its language; null for the worker's default */
    val workerVoice: String?,
)
