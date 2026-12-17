package cool.bitty.watch.hermes

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test

class ConversationTest {
    private val start = 1_800_000_000_000L

    @Test
    fun `a conversation goes on while the user keeps talking`() {
        val first = Conversation.key(start, null, 0L)
        assertEquals(first, Conversation.key(start + 29 * 60_000, first, start))
    }

    @Test
    fun `half an hour of quiet starts a new one`() {
        val first = Conversation.key(start, null, 0L)
        assertNotEquals(first, Conversation.key(start + 30 * 60_000, first, start))
    }

    @Test
    fun `the old shared conversation and a clock set back both start afresh`() {
        assertNotEquals("bitty-watch", Conversation.key(start, "bitty-watch", start))
        val first = Conversation.key(start, null, 0L)
        assertNotEquals(first, Conversation.key(start - 60_000, first, start))
    }
}
