package cool.bitty.watch

import java.util.concurrent.atomic.AtomicReference
import kotlinx.coroutines.CompletableDeferred

/** One deliberate hold gesture. Release keeps the audio; cancellation never
 * does. A cancelled pointer gesture cannot be resurrected by a later up. */
internal class VoiceHold {
    private enum class State { Held, Released, Cancelled }
    private val state = AtomicReference(State.Held)
    private val done = CompletableDeferred<Boolean>()
    val active get() = state.get() == State.Held
    val cancelled get() = state.get() == State.Cancelled

    fun release() {
        if (state.compareAndSet(State.Held, State.Released)) done.complete(true)
    }
    fun cancel() {
        state.set(State.Cancelled)
        done.complete(false)
    }
    suspend fun awaitRelease() = done.await() && !cancelled
}

/** Only final server recognition becomes a draft. Nothing here submits it. */
internal sealed interface VoiceDraft {
    data class Review(val text: String, val language: String?) : VoiceDraft
    data object NoSpeech : VoiceDraft
    data object NoMicrophone : VoiceDraft
    data object NoWorker : VoiceDraft
    data object RecognitionFailed : VoiceDraft
    data object Cancelled : VoiceDraft
}
