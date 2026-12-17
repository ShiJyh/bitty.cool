package cool.bitty.watch

import kotlinx.coroutines.CancellationException

/**
 * What the background microphone is asked for ([BittyService]'s, main thread
 * only): listening all day, the names she answers to, and whether speech
 * recognition holds it meanwhile. This is the one record of it: a sticky
 * restart restores it without Bitty, so Bitty compares against it rather
 * than a copy of her own.
 */
class MicRequests {
    var listening = false
        private set

    /** the names she answers to, while she does */
    var names: List<String>? = null
        private set

    /** speech recognition has the microphone: the recorder holds off */
    var held = false
        private set

    val wanted: Boolean get() = listening || names != null

    /** Brought back after the process ended, as [MicGate] allows. */
    fun restore(background: MicGate.Background) {
        listening = background.allDay
        names = background.names
    }

    fun listen() {
        listening = true
    }

    /** False when it wasn't listening all day. */
    fun stopListening(): Boolean = listening.also { listening = false }

    /** Listens for `names` (none: null); false when it already was, compared
     * with what's asked here, restored or not, never a copy kept elsewhere. */
    fun listenFor(names: List<String>?): Boolean = (names != this.names).also { this.names = names }

    /** Asked for nothing at all: Pause, a server forgotten, or Android
     * refusing the microphone. */
    fun clear() {
        listening = false
        names = null
    }

    /**
     * Speech recognition takes the microphone: `onHeld` stops the recorder,
     * and `freed` waits for it to let go. Cancelled while it waits (Pause
     * ending what was being heard), the hold is let go before the
     * cancellation goes on, or the recorder would hold off for good.
     */
    suspend fun hold(onHeld: () -> Unit, freed: suspend () -> Unit) {
        if (!held) {
            held = true
            onHeld()
        }
        try {
            freed()
        } catch (e: CancellationException) {
            held = false
            throw e
        }
    }

    /** False when it wasn't held. */
    fun release(): Boolean = held.also { held = false }
}
