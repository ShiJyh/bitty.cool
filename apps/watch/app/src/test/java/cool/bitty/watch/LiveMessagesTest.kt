package cool.bitty.watch

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.assertFalse
import cool.bitty.watch.server.Push
import org.junit.Test

class LiveMessagesTest {
    @Test fun `polling switch stays independent of push readiness`() {
        assertTrue(LiveMessages.shouldPoll(true, false))
        assertFalse(LiveMessages.shouldPoll(false, false))
        assertFalse(LiveMessages.shouldPoll(false, true))
        assertFalse(LiveMessages.shouldPoll(true, true))
    }
    @Test fun `fallback stops only after a selected available shared transport is confirmed and tested`() {
        assertTrue(Push.canUseSharedPush(true, true, true, true, true))
        for (missing in 0..4) {
            val flags = BooleanArray(5) { it != missing }
            assertFalse(Push.canUseSharedPush(flags[0], flags[1], flags[2], flags[3], flags[4]))
        }
    }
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
