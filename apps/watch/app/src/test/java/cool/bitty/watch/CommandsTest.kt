package cool.bitty.watch

import org.junit.Assert.assertEquals
import org.junit.Test

class CommandsTest {
    private val known = Commands.parse(
        """{
            "commands": [
                {"id": "wake desktop", "phrases": ["wakedesktop", "turnondesktop"]},
                {"id": "status pc2", "phrases": ["ispc2up"]},
                {"id": "custom printerstatus", "phrases": ["printerstatus"], "said_as": ["printer status"],
                 "command": "status.sh", "description": "How far the print is."}
            ],
            "home": ["turnon", "turnoff", "set"],
            "disabled": [
                {"id": "custom nasoff2", "said_as": ["nas down"], "command": "nas-power off", "description": "A switched-off one.",
                 "enabled": false}
            ],
            "proposals": [
                {"id": "custom nasoff", "said_as": ["nas off", "shut the NAS down"], "command": "nas-power off",
                 "description": "Turns the NAS off."}
            ]
        }""",
    )

    @Test
    fun `a phrase is matched however it was heard`() {
        assertEquals("wake desktop", known.phrases[Commands.said("Wake Desktop.")])
        assertEquals("wake desktop", known.phrases[Commands.said("Hey Bitty, wake desktop please")])
        // as the server's said() gives them (test_phrases_compare_as_the_watch_compares_them)
        assertEquals("wakedesktop", Commands.said("Hey Bitty, wake desktop please"))
        assertEquals("wakedesktop", Commands.said("please wake Desktop"))
        assertEquals("wake desktop", known.phrases[Commands.said("Turn on desktop")])
        assertEquals("status pc2", known.phrases[Commands.said("Is PC 2 up?")])
        assertEquals("custom printerstatus", known.phrases[Commands.said("Printer status?")])
    }

    @Test
    fun `anything more than the phrase goes to Hermes`() {
        assertEquals(null, known.phrases[Commands.said("wake desktop and start a game")])
        assertEquals(null, known.phrases[Commands.said("why won't desktop wake")])
    }

    @Test
    fun `a proposal is shown, not run, until it's approved`() {
        assertEquals(null, known.phrases[Commands.said("nas off")])
        assertEquals(
            listOf(Proposed("custom nasoff", "Turns the NAS off.", listOf("nas off", "shut the NAS down"), "nas-power off")),
            known.proposals,
        )
        // switched off: listed (to switch on again), never matched
        assertEquals(listOf("custom nasoff2" to false, "custom printerstatus" to true), known.approved.map { it.id to it.enabled })
        assertEquals(null, known.phrases[Commands.said("nas down")])
    }

    @Test
    fun `home commands are recognized by how they start`() {
        assertEquals(listOf("turnon", "turnoff", "set"), known.homeStarts)
        val home = { words: String -> Commands.startsLikeHome(words, known.homeStarts) }
        assertEquals(true, home("Turn off the bedroom light"))
        assertEquals(true, home("Hey Bitty, set the AC to 24"))
        assertEquals(false, home("what's the time in London"))
    }

    @Test
    fun `home assistant hears the command without Bitty's name or please`() {
        assertEquals("turn off the bedroom light", Commands.forHome("Hey Bitty, turn off the bedroom light"))
        assertEquals("turn on the desk plug", Commands.forHome("Bitty turn on the desk plug please."))
        assertEquals("set the bitty lamp to 50%", Commands.forHome("please set the bitty lamp to 50%"))
    }

    @Test
    fun `phrases come back from Phrases as they were, a comma inside one included`() {
        val phrases = listOf("lights on, downstairs", "how's the server", "is the NAS up")
        val back = Commands.phrases(Commands.typed(phrases))
        assertEquals(phrases.map(Commands::said), back.map(Commands::said))
        assertEquals(listOf("lights on", "kitchen"), Commands.phrases(" lights on ,, kitchen, "))
    }
}
