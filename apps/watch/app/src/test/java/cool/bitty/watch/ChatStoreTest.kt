package cool.bitty.watch

import java.io.IOException
import java.nio.file.Files
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class ChatStoreTest {
    private val file = Files.createTempDirectory("chat").resolve("chat.json").toFile()
    private val before = listOf(Line(mine = true, text = "remind me at six"), Line(mine = false, text = "I will."))

    // The store's writer runs as long as the app; here, until each test ends.
    // Not backgroundScope: advanceUntilIdle leaves its work undone.
    private val running = mutableListOf<Job>()

    private fun TestScope.store(): ChatStore {
        val dispatcher = StandardTestDispatcher(testScheduler)
        val job = Job().also(running::add)
        return ChatStore(ChatLog(file), CoroutineScope(dispatcher + job), dispatcher)
    }

    @After
    fun stop() = running.forEach { it.cancel() }

    @Test
    fun `a message that comes in while the chat is loading is kept with it`() = runTest {
        ChatLog(file).save(before)
        val store = store()

        // a cold start for a message: the process may be stopped right after
        store.append(Line(mine = false, text = "It's six."))

        assertEquals(before + Line(mine = false, text = "It's six."), ChatLog(file).load())
        assertEquals(ChatLog(file).load(), store.chat.value)
    }

    @Test
    fun `lines are written in the order they were said`() = runTest {
        val store = store()
        (1..20).forEach { store.add(Line(mine = it % 2 == 0, text = "line $it")) }
        advanceUntilIdle()

        assertEquals((1..20).map { "line $it" }, ChatLog(file).load().map { it.text })
    }

    @Test
    fun `a cleared chat stays cleared, whatever was being written`() = runTest {
        ChatLog(file).save(before)
        val store = store()
        store.add(Line(mine = true, text = "one more"))
        store.clear()
        advanceUntilIdle()

        assertEquals(emptyList<Line>(), ChatLog(file).load())
        assertEquals(emptyList<Line>(), store.chat.value)
    }

    @Test
    fun `a line that couldn't be written isn't reported as kept`() = runTest {
        // a "file" whose folder is a file: every write fails
        val blocked = Files.createTempFile("not-a-folder", "").toFile()
        val dispatcher = StandardTestDispatcher(testScheduler)
        val store = ChatStore(ChatLog(blocked.resolve("chat.json")), CoroutineScope(dispatcher + Job().also(running::add)), dispatcher)

        val failure = runCatching { store.append(Line(mine = false, text = "It's six.")) }.exceptionOrNull()

        assertTrue(failure is IOException)
    }
}
