package cool.bitty.watch.wake

/**
 * Words as the wake-word model's pieces: the model is SentencePiece's
 * unigram kind (`wake/bpe.vocab`, each piece with its log probability), so a
 * phrase splits into the pieces whose scores add up highest (Viterbi over the
 * phrase), each word starting with `▁`. The keyword spotter takes keywords
 * only as pieces. The model was trained on upper-case English: words are
 * upper-cased first. Plain so it's tested on the JVM against SentencePiece's
 * own splits.
 */
class Wordpieces(private val scores: Map<String, Float>) {
    private val longest = scores.keys.maxOf { it.length }
    private val unknown = scores.values.min() - UNKNOWN_PENALTY

    /** `phrase`'s pieces: "Hey Bitty" is ▁HE Y ▁BI T TY. */
    fun split(phrase: String): List<String> {
        val text = phrase.trim().split(Regex("\\s+")).joinToString("") { WORD + it.uppercase() }
        // best[i]: the highest score of the text up to i, and where its last piece began
        val best = FloatArray(text.length + 1) { Float.NEGATIVE_INFINITY }
        val from = IntArray(text.length + 1)
        best[0] = 0f
        for (end in 1..text.length) {
            for (start in maxOf(0, end - longest) until end) {
                if (best[start] == Float.NEGATIVE_INFINITY) continue
                val piece = text.substring(start, end)
                // a character it doesn't know stands alone, at a cost
                val score = scores[piece] ?: if (end - start == 1) unknown else continue
                if (best[start] + score > best[end]) {
                    best[end] = best[start] + score
                    from[end] = start
                }
            }
        }
        val pieces = ArrayDeque<String>()
        var end = text.length
        while (end > 0) {
            pieces.addFirst(text.substring(from[end], end))
            end = from[end]
        }
        return pieces
    }

    companion object {
        private const val WORD = "▁"

        /** A hit's pieces as the spotter gives them back (a word's mark as a
         * space), written as [split] writes them. */
        fun asSplit(tokens: Array<String>): String = tokens.joinToString(" ") { it.replace(' ', WORD[0]) }

        // as SentencePiece scores a character it doesn't know
        private const val UNKNOWN_PENALTY = 10f

        /** The vocabulary as `bpe.vocab` has it: a piece and its score a line. */
        fun parse(vocab: String): Wordpieces = Wordpieces(
            vocab.lineSequence()
                .mapNotNull { line -> line.split('\t').takeIf { it.size == 2 } }
                .filterNot { (piece, _) -> piece.startsWith('<') && piece.endsWith('>') }
                .associate { (piece, score) -> piece to score.toFloat() },
        )
    }
}
