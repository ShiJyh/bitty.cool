package cool.bitty.watch.ambient

import java.util.concurrent.atomic.AtomicInteger

/**
 * What listening in the background did since it last said, for the battery's
 * record at home: seconds the microphone was heard, held a voice, were kept
 * in pieces, and given to her name's spotter; how often the spotter fired and
 * how often what followed went to the worker. Counts only, never words: it
 * goes home with the next piece ([Uploads]), beside the battery's level.
 */
object Counts {
    /** to-her: called first thing; named: later in what was said, for Hermes to
     * judge; no-name: the transcript has none of her names; unheard: the worker
     * couldn't hear it; not-them: not the user's voice (Only my voice). */
    val OUTCOMES = listOf("to-her", "named", "no-name", "unheard", "not-them")

    private val heard = AtomicInteger()
    private val voiced = AtomicInteger()
    private val kept = AtomicInteger()
    private val spotted = AtomicInteger()
    private val fired = AtomicInteger()
    private val worker = AtomicInteger()

    // what came of each call by her name (see [called])
    private val calls = OUTCOMES.associateWith { AtomicInteger() }

    /** A chunk of the recorder's ([Recorder.CHUNK_MS]) was heard; `voice` when it held one. */
    internal fun heard(voice: Boolean) {
        heard.incrementAndGet()
        if (voice) voiced.incrementAndGet()
    }

    internal fun kept() = kept.incrementAndGet()

    internal fun spotted(chunks: Int) = spotted.addAndGet(chunks)

    internal fun fired() = fired.incrementAndGet()

    /** What was said around her name went to the worker. */
    fun askedWorker() = worker.incrementAndGet()

    /** What came of a call by her name: one of [OUTCOMES]. */
    fun called(outcome: String) {
        calls.getValue(outcome).incrementAndGet()
    }

    private val all = listOf(heard, voiced, kept, spotted, fired, worker) + OUTCOMES.map { calls.getValue(it) }

    /** What's counted since it last said, taken (counting goes on from zero);
     * null when nothing was heard. [Taken.putBack] when it didn't get home. */
    fun take(): Taken? {
        val values = all.map { it.getAndSet(0) }
        if (values[0] == 0) {
            putBack(values)
            return null
        }
        return Taken(values)
    }

    private fun putBack(values: List<Int>) = all.zip(values).forEach { (count, n) -> count.addAndGet(n) }

    class Taken internal constructor(private val values: List<Int>) {
        /** `heard=600 voice=40 kept=45 spotted=10 fired=1 worker=1 toher=1 named=0 noname=0
         * unheard=0 notthem=0`: seconds, then times. */
        val line: String
            get() {
                val s = { at: Int -> values[at] * Recorder.CHUNK_MS / 1000 }
                // the outcomes come last, as [all] lists them
                val first = values.size - OUTCOMES.size
                val outcomes = OUTCOMES.withIndex().joinToString("") { (i, name) -> " ${name.replace("-", "")}=${values[first + i]}" }
                return "heard=${s(0)} voice=${s(1)} kept=${s(2)} spotted=${s(3)} fired=${values[4]} worker=${values[5]}$outcomes"
            }

        fun putBack() = putBack(values)
    }
}
