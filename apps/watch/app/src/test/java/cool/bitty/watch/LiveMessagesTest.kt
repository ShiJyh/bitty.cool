package cool.bitty.watch

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class LiveMessagesTest {
    @Test fun `server chooses interval within battery-safe bounds`() {
        assertEquals(120, LiveMessagesService.parseBatch("""{}""").seconds)
        assertEquals(240, LiveMessagesService.parseBatch("""{"interval_seconds":240}""").seconds)
        assertEquals(60, LiveMessagesService.parseBatch("""{"interval_seconds":1}""").seconds)
        assertEquals(3600, LiveMessagesService.parseBatch("""{"interval_seconds":99999}""").seconds)
    }
    @Test fun `short poll receives cursor and original push payload`() {
        val batch = LiveMessagesService.parseBatch("""{"cursor":"abcdef:12","sync":true,"interval_seconds":120,"events":[{"msg":"x","kind":"message","exp":99999,"text":"hello"}]}""")
        assertEquals("abcdef:12", batch.cursor)
        assertTrue(batch.sync)
        assertEquals(1, batch.events.size)
    }
}
