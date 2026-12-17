package cool.bitty.watch

import java.io.IOException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * The chat, in memory and on the watch. What was said before is loaded first;
 * every change after it goes through one queue, applied and written in the
 * order it was asked for, so a line is never lost to an older write, to a
 * clear, or to the load.
 */
class ChatStore(
    private val log: ChatLog,
    scope: CoroutineScope,
    private val io: CoroutineDispatcher = Dispatchers.IO,
    private val onError: (IOException) -> Unit = {},
) {
    private class Change(val apply: (List<Line>) -> List<Line>, val written: CompletableDeferred<Unit>?)

    private val lines = MutableStateFlow<List<Line>>(emptyList())
    val chat: StateFlow<List<Line>> = lines.asStateFlow()

    private val changes = Channel<Change>(Channel.UNLIMITED)

    init {
        scope.launch {
            lines.value = withContext(io) { log.load() }
            for (change in changes) {
                lines.update(change.apply)
                try {
                    withContext(io) { log.save(lines.value) }
                    change.written?.complete(Unit)
                } catch (e: IOException) {
                    onError(e)
                    change.written?.completeExceptionally(e)
                }
            }
        }
    }

    /** Adds a line, written in its turn. */
    fun add(line: Line) {
        changes.trySend(Change({ (it + line).takeLast(ChatLog.KEPT) }, null))
    }

    /** Adds a line and returns once it's written: for a message that may be
     * all this process does before it's stopped. An IOException when it
     * couldn't be written (the line is still in the chat until the app stops). */
    suspend fun append(line: Line) = changeAndWait { (it + line).takeLast(ChatLog.KEPT) }

    fun clear() {
        changes.trySend(Change({ emptyList() }, null))
    }

    private suspend fun changeAndWait(apply: (List<Line>) -> List<Line>) {
        val written = CompletableDeferred<Unit>()
        changes.send(Change(apply, written))
        written.await()
    }
}
