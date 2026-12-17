package cool.bitty.watch

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Test

class ChatLogTest {
    private val file = Files.createTempDirectory("chat").resolve("chat.json").toFile()
    private val log = ChatLog(file)

    @Test
    fun `the chat comes back as it was saved`() {
        val chat = listOf(Line(mine = true, text = "how far is the moon?"), Line(mine = false, text = "About 384,000 km."))
        log.save(chat)
        assertEquals(chat, log.load())
    }

    @Test
    fun `a cleared chat stays cleared`() {
        log.save(listOf(Line(mine = true, text = "hello")))
        log.save(emptyList())
        assertEquals(emptyList<Line>(), log.load())
    }

    @Test
    fun `only the latest lines are kept`() {
        log.save((1..ChatLog.KEPT + 5).map { Line(mine = it % 2 == 0, text = "line $it") })
        val kept = log.load()
        assertEquals(ChatLog.KEPT, kept.size)
        assertEquals("line 6", kept.first().text)
    }

    @Test
    fun `a missing or damaged file is an empty chat`() {
        assertEquals(emptyList<Line>(), log.load())
        file.writeText("{not json")
        assertEquals(emptyList<Line>(), log.load())
    }
}
