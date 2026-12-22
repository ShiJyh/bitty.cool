package cool.bitty.watch

import cool.bitty.watch.voice.voiceLabel
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ReplyTest {
    @Test
    fun `only the first paragraph is said`() {
        val reply = "It's 22 degrees and clear.\nNo rain today.\n\nHourly:\n18:00 21°\n21:00 19°"
        assertEquals("It's 22 degrees and clear. No rain today.", spokenPart(reply))
    }

    @Test
    fun `markdown that slips through is not read out`() {
        assertEquals("Done: the backup ran.", spokenPart("**Done**: the `backup` ran."))
    }

    @Test
    fun `a streamed answer is said a sentence at a time, and its details never`() {
        val saying = Saying()
        assertNull(saying.add("It's 22 deg"))
        assertNull(saying.add("rees and clear."))
        assertEquals("It's 22 degrees and clear.", saying.add(" No rain"))
        assertEquals("No rain today.", saying.add(" today.\n\nHourly: 18:00 21°."))
        assertNull(saying.add(" More details. Even more."))
        assertNull(saying.finish("It's 22 degrees and clear. No rain today.\n\nHourly: 18:00 21°. More details. Even more."))
    }

    @Test
    fun `what the stream hadn't finished is said when the run ends`() {
        val saying = Saying()
        assertEquals("Kal subah 6 baje.", saying.add("Kal subah 6 baje. Alarm"))
        assertEquals("Alarm laga diya", saying.finish("Kal subah 6 baje. Alarm laga diya"))
    }

    @Test
    fun `other scripts' full stops end a sentence too`() {
        assertEquals("हो गया।", Saying().add("हो गया। बाकी"))
    }

    @Test
    fun `what Hermes says before a tool is said whole, then the answer`() {
        val saying = Saying()
        assertNull(saying.add("Let me check the disk"))
        assertEquals("Let me check the disk", saying.endMessage())
        assertEquals("It's 40% full.", saying.add("It's 40% full. "))
        assertNull(saying.finish("It's 40% full."))
    }

    @Test
    fun `an answer the stream didn't tell is said whole`() {
        assertEquals("It's 40% full.", Saying().finish("It's 40% full.\n\n/dev/sda 40%"))
        val saying = Saying()
        saying.add("Checking. ")
        assertEquals("It's 40% full.", saying.finish("It's 40% full."))
    }

    @Test
    fun `voices read as their language and letter`() {
        assertEquals("British English", voiceLabel("en-gb-x-gba-network"))
        assertEquals("American English", voiceLabel("en-us-x-iuc-network"))
        assertEquals("English (Nigeria)", voiceLabel("en-ng-x-tfn-network"))
        assertEquals("Spanish (United States)", voiceLabel("es-us-x-esd-network"))
    }
    @Test
    fun `Chinese punctuation streams without whitespace`() {
        val saying = Saying()
        assertEquals("你好。", saying.add("你好。"))
        assertEquals("天气好吗？", saying.add("天气好吗？"))
        assertEquals("我在这里！", saying.add("我在这里！"))
    }
}
