package cool.bitty.watch.hermes

/**
 * Which conversation on Hermes a question from the wrist goes to. One goes on
 * while the user keeps talking; after [IDLE_MS] without a word, the next question
 * starts a new one. A long conversation makes every answer slower to start
 * (the model rereads all of it), and what matters from earlier ones Hermes
 * keeps in its memory, and its session search.
 */
object Conversation {
    const val IDLE_MS = 30 * 60 * 1000L
    private const val PREFIX = "bitty-watch-"

    /** The session key for a question asked at `now` (wall clock, ms), given
     * the current key and when it was last asked into, if there is one. */
    fun key(now: Long, current: String?, lastAskedAt: Long): String =
        if (current != null && current.startsWith(PREFIX) && now - lastAskedAt in 0..<IDLE_MS) {
            current
        } else {
            PREFIX + now.toString(36)
        }
}
