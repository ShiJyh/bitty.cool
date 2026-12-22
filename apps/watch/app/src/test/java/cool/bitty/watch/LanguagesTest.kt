package cool.bitty.watch

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class LanguagesTest {
    @Test
    fun `Hermes is told to answer in the language spoken only when there is a second`() {
        assertNull(Languages.instructions(null))
        assertNull(Languages.instructions("xx"))
        val hindi = Languages.instructions("hi")!!
        assertTrue("English and Hindi" in hindi && "Devanagari" in hindi)
        assertTrue(Languages.instructions("es")!!.endsWith("mixed them."))
    }

    @Test
    fun `a reply is in the language spoken, as the ears and the text tell`() {
        val never: (String) -> String? = { error("not asked") }
        // with Hindi, the script decides what the watch's recognizer heard
        // (India's Hindi, which hears English too, and says no language)
        assertEquals("en", Languages.of("what time is it", null, "hi", never))
        assertEquals("hi", Languages.of("कल का weather कैसा रहेगा", "en", "hi", never))
        // the worker's Whisper heard Hindi and wrote it in Latin letters
        assertEquals("hi", Languages.of("Bitty, light band karo", "hi", "hi", never))
        assertEquals("en", Languages.of("बत्ती बंद करो", null, null, never))
        // another: what the ears heard, else what the text reads as
        assertEquals("es", Languages.of("apaga la luz", "es", "es", never))
        assertEquals("en", Languages.of("turn off the light", "en", "es", never))
        assertEquals("es", Languages.of("apaga la luz", null, "es") { "es" })
        assertEquals("en", Languages.of("apaga la luz", "fr", "es") { null })
    }
    @Test
    fun `Chinese locale defaults to Mandarin and Han characters take priority`() {
        val zh = java.util.Locale.forLanguageTag("zh-CN")
        assertEquals("zh", Languages.effectiveSecond(null, zh))
        assertNull(Languages.effectiveSecond(null, java.util.Locale.US))
        assertEquals("es", Languages.effectiveSecond("es", zh))
        assertTrue(Languages.of("zh")!!.listenAs.startsWith("zh-"))
        assertTrue(Languages.instructions("zh")!!.contains("Simplified Chinese"))
        assertEquals("zh", Languages.of("今天北京天气如何", "en", "zh") { error("not asked") })
        assertEquals("en", Languages.of("check Codex", "en", "zh") { error("not asked") })
        assertEquals("zh", Languages.of("ni hao", "zh", "zh") { error("not asked") })
    }
}
