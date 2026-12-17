package cool.bitty.watch

/**
 * Whether what the user said thanks her or is fond of her ("thanks",
 * "thank you", "love you", "well done"…): her answer then ends in love,
 * not just happy. English only, as her ears are for now.
 */
object Thanks {
    private val WORDS = Regex(
        """\b(thanks|thank you|thank u|thx|cheers|love you|good job|well done|nice one|good girl|you're the best|you are the best|you rock|awesome)\b""",
        RegexOption.IGNORE_CASE,
    )

    fun said(words: String): Boolean = WORDS.containsMatchIn(words)
}
