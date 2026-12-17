package cool.bitty.watch.server

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PushedTest {
    private val now = 1_800_000_000L

    @Test
    fun `each kind the server sends opens to what the watch shows`() {
        assertEquals(
            "a1b2c3d4e5f60718" to Pushed.Message("Bitty", "नमस्ते, the backup finished."),
            Pushed.parse("""{"msg":"a1b2c3d4e5f60718","exp":$now,"kind":"message","title":"Bitty","text":"नमस्ते, the backup finished."}""", now),
        )
        assertEquals(
            Pushed.Item(7, "q:ses_1", "#7 Deploy?", "ok to ship?"),
            Pushed.parse("""{"msg":"1","exp":$now,"kind":"chamber","id":7,"ref":"q:ses_1","title":"#7 Deploy?","text":"ok to ship?"}""", now)?.second,
        )
        assertEquals(Pushed.Listed, Pushed.parse("""{"msg":"1","exp":$now,"kind":"chamber","cleared":true}""", now)?.second)
        assertEquals(Pushed.Settings, Pushed.parse("""{"msg":"1","exp":$now,"kind":"settings"}""", now)?.second)
        // a newer server's fields are ignored; padding is the sender's business, not JSON's
        assertEquals(Pushed.Settings, Pushed.parse("""{"msg":"1","exp":$now,"kind":"settings","new":[1]}""", now)?.second)
        // a message without a title is Bitty's
        assertEquals(Pushed.Message("Bitty", "Hi"), Pushed.parse("""{"msg":"1","exp":$now,"kind":"message","text":"Hi"}""", now)?.second)
    }

    @Test
    fun `what's late, unknown or malformed is dropped`() {
        assertNull(Pushed.parse("""{"msg":"1","exp":${now - 1},"kind":"settings"}""", now))
        assertNull(Pushed.parse("""{"msg":"1","exp":$now,"kind":"something-new"}""", now))
        assertNull(Pushed.parse("""{"exp":$now,"kind":"settings"}""", now))
        assertNull(Pushed.parse("""{"msg":"1","kind":"settings"}""", now))
        assertNull(Pushed.parse("""{"msg":"1","exp":$now,"kind":"message","text":" "}""", now))
        assertNull(Pushed.parse("""{"msg":{"x":1},"exp":$now,"kind":"settings"}""", now))
        // an id too long to keep, or one the kept list's commas would split
        assertNull(Pushed.parse("""{"msg":"${"a".repeat(65)}","exp":$now,"kind":"settings"}""", now))
        assertNull(Pushed.parse("""{"msg":"a,b","exp":$now,"kind":"settings"}""", now))
        assertNull(Pushed.parse("""[1, 2]""", now))
        assertNull(Pushed.parse("not json", now))
    }

    @Test
    fun `a message delivered twice is shown once, and only the last hundred ids are kept`() {
        val kept = (1..100).map { "m$it" }
        assertNull(Pushed.remember(kept, "m50"))
        val after = Pushed.remember(kept, "m101")!!
        assertEquals(100, after.size)
        assertEquals("m2", after.first())
        assertEquals("m101", after.last())
    }
}
