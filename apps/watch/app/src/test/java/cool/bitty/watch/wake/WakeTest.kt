package cool.bitty.watch.wake

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class WakeTest {
    private val names = listOf("Bitty", "hey computer")

    @Test
    fun `called first thing, after a greeting or not, however it was spelled`() {
        assertEquals(Address.ToHer("turn off the light."), Address.of("Bitty, turn off the light.", names))
        assertEquals(Address.ToHer("what time is it?"), Address.of("Hey Betty, what time is it?", names))
        assertEquals(Address.ToHer("is the NAS up"), Address.of("okay biddy is the NAS up", names))
        assertEquals(Address.ToHer("can you do xyz"), Address.of("Yo Bitty, can you do xyz", names))
        assertEquals(Address.ToHer("light band karo"), Address.of("Arre yaar Biti, light band karo", names, hindi = true))
        assertEquals(Address.ToHer("लाइट बंद करो"), Address.of("बिट्टी, लाइट बंद करो", names))
        assertEquals(Address.ToHer("बता दो"), Address.of("अरे बिटी बता दो", names, hindi = true))
        assertEquals(Address.ToHer(""), Address.of("Bitty.", names))
        assertEquals(Address.ToHer("lights"), Address.of("Hey, computer: lights", names))
    }

    @Test
    fun `hindi greetings open a call only when hindi is spoken`() {
        // "are" is English too: a question about her, not one to her
        assertEquals(Address.Named("Are Bitty and Sam coming?"), Address.of("Are Bitty and Sam coming?", names))
        assertEquals(Address.Named("Arre yaar Biti, light band karo"), Address.of("Arre yaar Biti, light band karo", names))
    }

    @Test
    fun `her name later is for Hermes to judge, with all that was said`() {
        val asked = "I was wondering if the NAS is up, Bitty can you please check?"
        assertEquals(Address.Named(asked), Address.of(asked, names))
        assertEquals(Address.Named("Can you check this, Bitty?"), Address.of("Can you check this, Bitty?", names))
        assertEquals(Address.Named("So I told Bitty about it."), Address.of("So I told Bitty about it.", names))
        assertEquals(Address.Named("मैंने बिट्टी से पूछा"), Address.of("मैंने बिट्टी से पूछा", names))
    }

    @Test
    fun `words that only look like her name are no one's`() {
        for (said in listOf("Kitty, turn off the light", "Billy, turn off the light", "That's bitter.", "Pretty petty.", "", "Turn the TV down")) {
            assertEquals(said, Address.Nobody, Address.of(said, names))
        }
    }

    @Test
    fun `with hindi spoken, beti (daughter) is never a call, only for hermes to judge`() {
        assertEquals(Address.ToHer("time?"), Address.of("Betty, time?", names))
        assertEquals(Address.Named("Beti, time?"), Address.of("Beti, time?", names, hindi = true))
        assertEquals(Address.Named("बेटी, खाना खा लो"), Address.of("बेटी, खाना खा लो", names, hindi = true))
        // her name as written is still a call
        assertEquals(Address.ToHer("time?"), Address.of("Bitty, time?", names, hindi = true))
        assertEquals(Address.ToHer("लाइट बंद करो"), Address.of("बिट्टी, लाइट बंद करो", names, hindi = true))
    }

    @Test
    fun `other names are found the same way`() {
        assertEquals(Address.ToHer("what's on today"), Address.of("Nova, what's on today", listOf("Nova")))
        assertEquals(Address.ToHer("time?"), Address.of("hey jarvis time?", listOf("Jarvis")))
        assertEquals(Address.Nobody, Address.of("Bitty, time?", listOf("Nova")))
    }

    @Test
    fun `devanagari is written out as it's said`() {
        assertEquals("bitti", latin("बिट्टी"))
        assertEquals("kal subah", latin("कल सुबह"))
        assertEquals(soundOf("Bitty"), soundOf("बिट्टी"))
    }

    @Test
    fun `a name as it may sound`() {
        assertEquals(listOf("BITTY", "BIDDY", "BETTY"), soundsOf("Bitty"))
        assertEquals(listOf("HEY COMPUTER", "HEY COMPUDER"), soundsOf("hey computer"))
        assertEquals(listOf("NOVA"), soundsOf("Nova"))
    }

    private fun chunk(n: Int) = byteArrayOf(n.toByte())

    @Test
    fun `quiet goes to no one, and a run without her name is let go`() {
        val utterances = Utterances()
        repeat(10) { assertEquals(emptyList<ByteArray>(), utterances.heard(chunk(it), false).listen) }
        // the run starts with the lead before the voice
        val first = utterances.heard(chunk(10), true)
        assertEquals((10 - Utterances.LEAD..10).toList(), first.listen.map { it[0].toInt() })
        repeat(Utterances.RESET - 1) { assertEquals(false, utterances.heard(chunk(11 + it), false).ended) }
        val ended = utterances.heard(chunk(20), false)
        assertEquals(true, ended.ended)
        assertNull(ended.said)
    }

    @Test
    fun `the spotter hears whole phrases, each afresh`() {
        val utterances = Utterances()
        val heard = (0 until 40).flatMap { utterances.heard(chunk(it), true).listen }
        assertEquals(40, heard.size)
        repeat(Utterances.RESET - 1) { utterances.heard(chunk(0), false) }
        assertEquals(true, utterances.heard(chunk(0), false).ended)
        // the next phrase is heard from its start, the quiet before it leading
        assertEquals(Utterances.LEAD + 1, utterances.heard(chunk(1), true).listen.size)
    }

    @Test
    fun `what's said around her name is kept until the speaker pauses`() {
        val utterances = Utterances()
        utterances.heard(chunk(0), false)
        utterances.heard(chunk(1), true)
        utterances.heard(chunk(2), true)
        utterances.name()
        // the spotter isn't needed now
        assertEquals(emptyList<ByteArray>(), utterances.heard(chunk(3), true).listen)
        repeat(Utterances.PAUSE - 1) { utterances.heard(chunk(4 + it), false) }
        val said = utterances.heard(chunk(99), false)
        assertEquals(true, said.ended)
        assertEquals(listOf(0, 1, 2, 3) + (4 until 3 + Utterances.PAUSE) + 99, said.said!!.map { it.toInt() })
        assertEquals(false, utterances.named)
    }

    @Test
    fun `only the last few seconds before her name are kept`() {
        val utterances = Utterances()
        repeat(100) { utterances.heard(chunk(it), true) }
        utterances.name()
        repeat(Utterances.PAUSE - 1) { utterances.heard(chunk(100), false) }
        val said = utterances.heard(chunk(100), false).said!!
        // the last BEFORE chunks of the talk, and the pause
        assertEquals(Utterances.BEFORE + Utterances.PAUSE, said.size)
        assertEquals(100 - Utterances.BEFORE, said[0].toInt())
    }

    @Test
    fun `after her name she waits a few seconds at most, and the speaker's own starts at her name`() {
        val utterances = Utterances()
        repeat(20) { utterances.heard(chunk(it), true) }
        utterances.name()
        // voices nearby never let a pause come
        repeat(Utterances.AFTER - 1) { assertEquals(false, utterances.heard(chunk(50), true).ended) }
        val step = utterances.heard(chunk(50), true)
        assertEquals(true, step.ended)
        assertEquals(20 + Utterances.AFTER, step.said!!.size)
        // her name itself, a moment before the spotter heard it, on
        assertEquals(20 - Utterances.NAME, step.fromName)
    }
}
