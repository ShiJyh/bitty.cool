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
}
