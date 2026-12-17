package cool.bitty.watch.wake

/**
 * Runs of speech in the background microphone, for her name: a run begins
 * at the first chunk the voice detector hears a voice in (with the [LEAD]
 * chunks before it) and ends after a little quiet, a phrase. Every chunk of a
 * phrase goes to the keyword spotter, as her name may come anywhere in it
 * ("I was wondering if…, Bitty can you check"): fed only each phrase's first
 * two seconds, it heard 4 of 21 times the user said her name in a week of
 * their recordings; fed whole phrases (and raised in level, [WakeWords]),
 * 11. It costs about 40% of a core while
 * it hears, which is only while someone talks. Once the spotter hears her
 * name ([named]), the run is kept, from a few
 * seconds before the name, until the speaker pauses or [AFTER] has passed:
 * that's what was said to her ("Bitty, turn off the light"), with no gap,
 * since the microphone never changed hands. Plain so it's tested on the JVM.
 */
internal class Utterances {
    /** What to do after a chunk: give the spotter `listen`, and hear `said`
     * (what was said around her name) when it's done, the speaker's own from
     * byte `fromName` (her name on); `ended` when the run did, so the spotter
     * starts afresh. */
    data class Step(val listen: List<ByteArray>, val said: ByteArray? = null, val ended: Boolean = false, val fromName: Int = 0)

    private val lead = ArrayDeque<ByteArray>()
    private var run: ArrayDeque<ByteArray>? = null
    private var quiet = 0

    /** chunks in the run when the spotter heard her name */
    private var nameAt = 0

    /** The spotter heard her name in this run. */
    var named = false
        private set

    fun heard(chunk: ByteArray, voiced: Boolean): Step {
        val current = run
        if (current == null) {
            if (!voiced) {
                lead.addLast(chunk)
                if (lead.size > LEAD) lead.removeFirst()
                return Step(emptyList())
            }
            val started = ArrayDeque(lead).apply { addLast(chunk) }
            lead.clear()
            run = started
            quiet = 0
            return Step(started.toList())
        }
        current.addLast(chunk)
        quiet = if (voiced) 0 else quiet + 1
        // before her name, only the last few seconds may be what's said to her
        if (!named) while (current.size > BEFORE) current.removeFirst()
        val over = if (named) quiet >= PAUSE || current.size - nameAt >= AFTER else quiet >= RESET
        if (!over) return Step(if (named) emptyList() else listOf(chunk))
        run = null
        val said = if (named) joined(current) else null
        val fromName = current.take(maxOf(0, nameAt - NAME)).sumOf { it.size }
        named = false
        // the quiet that ended it leads the next
        current.takeLast(minOf(quiet, LEAD)).forEach(lead::addLast)
        return Step(emptyList(), said, ended = true, fromName = if (said != null) fromName else 0)
    }

    private fun joined(chunks: Collection<ByteArray>): ByteArray {
        val all = ByteArray(chunks.sumOf { it.size })
        var at = 0
        for (chunk in chunks) {
            chunk.copyInto(all, at)
            at += chunk.size
        }
        return all
    }

    fun name() {
        val current = run ?: return
        named = true
        nameAt = current.size
    }

    companion object {
        // in chunks of the recorder's (200 ms)
        const val LEAD = 2

        // what's said before her name may be the question ("I was wondering
        // if…, Bitty, can you check"): up to 8 s of it
        const val BEFORE = 40

        // after her name, a second's quiet ends it: a breath after "Bitty…" doesn't
        const val PAUSE = 5
        const val RESET = 4

        // after her name, at most 8 s: a request runs a few seconds, and other
        // voices nearby (a TV, people talking) never let the quiet come, so
        // without it she waited up to 20 s, and the clip grew more theirs. A
        // request longer than that is cut there
        const val AFTER = 40

        // her name itself, before the spotter heard it (2 s): the spotter
        // fires a moment after the word, and the name is said in the speaker's voice
        const val NAME = 10
    }
}
