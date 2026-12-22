package cool.bitty.watch

import cool.bitty.watch.server.Connected
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive

/**
 * What the microphone may be opened for, Pause first: while she's paused,
 * nothing opens it, whatever else is on (all day, her name, a question, a
 * follow-up, a sentence read to learn the user's voice). Everything that
 * opens it asks here, so a new way in can't forget Pause.
 */
object MicGate {
    /** What the background microphone is for: listening all day, and the
     * names she answers to (null: none). */
    data class Background(val allDay: Boolean, val names: List<String>?) {
        val wanted: Boolean get() = allDay || names != null
    }

    /** The background microphone as `talk` has it: nothing while paused. */
    fun background(talk: Talk): Background =
        if (talk.paused) Background(allDay = false, names = null) else Background(talk.ambient, names(talk))

    /** The names she answers to now: none unless it's on, she isn't paused,
     * and the worker's ears can hear what's said around them (they alone
     * confirm a call). */
    fun names(talk: Talk): List<String>? =
        talk.wakeWords.takeIf { talk.wake && !talk.paused && talk.hearOn == WORKER && mayHaveWorker(talk.connected) }

    /** A worker the server has, or may have: until it says, the worker is
     * tried, and the watch's own takes over if it doesn't answer. */
    fun mayHaveWorker(connected: Connected): Boolean = !connected.known || connected.worker

    /** A vendor watch with no native recognizer must use a configured server,
     * even when a previous server error started the short fallback cooldown. */
    fun useWorkerForTap(connected: Connected, nativeAvailable: Boolean, selectedWorker: Boolean, workerReady: Boolean): Boolean =
        mayHaveWorker(connected) && (!nativeAvailable || (selectedWorker && workerReady))

    /** Whether a capture of its own (a question, a follow-up, what follows
     * her name, a sentence read to learn the voice) may open the microphone. */
    fun mayCapture(talk: Talk): Boolean = !talk.paused

    /**
     * One capture at a time that Pause refuses and ends: [run] gives null
     * when `paused` is already on, and [pause] cancels the one under way.
     * Used from the main thread only, so Pause can't come between the check
     * and the capture starting.
     */
    class Capture(private val paused: () -> Boolean) {
        private var running: Job? = null

        /** What `capture` gave, or null when she's paused before it starts or
         * while it runs. A caller that's cancelled stays cancelled. */
        suspend fun <T> run(capture: suspend () -> T?): T? {
            if (paused()) return null
            return try {
                coroutineScope {
                    val under = async { capture() }
                    running = under
                    under.await()
                }
            } catch (e: CancellationException) {
                // ended by Pause, not by the caller: there's simply nothing
                currentCoroutineContext().ensureActive()
                null
            } finally {
                running = null
            }
        }

        /** Pause turned on: the capture under way ends. */
        fun pause() {
            running?.cancel()
        }
    }
}
