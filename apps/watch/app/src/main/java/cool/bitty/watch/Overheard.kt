package cool.bitty.watch

/**
 * A follow-up is heard without the user tapping Bitty or calling her: they may be
 * asking her, or talking to someone else, or a TV may be. Hermes is told so
 * for that run, and answers with [QUIET] alone unless it's clearly for her;
 * the watch then lets it pass without a word, as if nothing was heard. In
 * doubt she stays quiet: a missed follow-up costs the user a tap, while answering
 * their talk with someone else barges in. Her name heard later in a sentence
 * is judged the same way ([CALLED]).
 */
object Overheard {
    const val QUIET = "∅"

    const val INSTRUCTIONS =
        "The watch heard this right after your last answer, without the user tapping it or calling you: " +
            "they may be asking you a follow-up, or talking to someone else in the room (perhaps in another " +
            "language, and \"tell him…\" or \"ask her…\" said to a person), or it may be a TV or video nearby. " +
            "Answer only if it clearly continues your conversation or clearly speaks to you. " +
            "Otherwise, and whenever you're unsure, reply with exactly $QUIET and nothing else, and do nothing: " +
            "a follow-up you miss costs the user a tap, but answering their conversation with someone else interrupts them."

    /** Her name was heard, but not first thing in what was said: the user may be asking her with it
     * anywhere ("I was wondering if…, Bitty can you check"), or talking about her. */
    const val CALLED =
        "The watch's microphone heard your name in this, without the user tapping the watch: they may be " +
            "asking you, with your name anywhere in it (\"I was wondering if…, Bitty can you check?\"), or " +
            "talking about you to someone else (\"I told Bitty about it\"), or it may be a TV or video nearby. " +
            "Answer if they're asking you. If they're talking about you, or it isn't the user, or you're unsure, " +
            "reply with exactly $QUIET and nothing else, and do nothing."

    /** Whether a reply so far could still be the quiet answer alone. */
    fun mayBeQuiet(reply: String): Boolean = QUIET.startsWith(reply.trim())

    /** Whether a whole reply is Hermes letting it pass. */
    fun isQuiet(reply: String): Boolean = reply.trim() == QUIET
}
