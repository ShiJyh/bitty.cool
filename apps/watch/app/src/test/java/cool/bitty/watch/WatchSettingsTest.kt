package cool.bitty.watch

import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Test

class WatchSettingsTest {
    @Test
    fun `settings read from the server, and sent back in its shape`() {
        val remote = WatchSettings.parse(
            """{"watch": {"speak": false, "follow_ups": true, "voice": null, "ambient": true}, "changed_at": "2026-11-30T12:00:00.000+05:30"}""",
        )
        assertEquals(Remote(Shared(speak = false, followUps = true, voice = null, ambient = true), "2026-11-30T12:00:00.000+05:30", setOf("speak", "follow_ups", "voice", "ambient")), remote)
        assertEquals(
            """{"speak":false,"follow_ups":true,"voice":null,"ambient":true,"hearing":"worker","speaking":"worker","worker_voice":null,"wake":false,"wake_words":["Bitty"],"second_language":null,"voice_second":null,"worker_voice_second":null,"only_me":false,"pages":["chat","agents"],"paused":false}""",
            WatchSettings.toJson(remote.settings).toString(),
        )
        assertEquals(null, WatchSettings.parse("""{"watch": {"speak": true, "follow_ups": false, "voice": "en-gb-x-gba-network", "ambient": false}, "changed_at": null}""").changedAt)
    }

    @Test
    fun `where Bitty hears and speaks comes and goes with the rest`() {
        val remote = WatchSettings.parse(
            """{"watch": {"speak": true, "follow_ups": false, "voice": null, "ambient": false, "hearing": "watch", "speaking": "worker", "worker_voice": "bf_emma"}, "changed_at": null}""",
        )
        assertEquals(Shared(speak = true, followUps = false, voice = null, ambient = false, hearing = WATCH, speaking = WORKER, workerVoice = "bf_emma"), remote.settings)
        val mine = remote.settings.copy(hearing = WORKER, workerVoice = null)
        assertEquals(mine, WatchSettings.merged(remote.settings, mine, setOf("hearing", "worker_voice")))
    }

    @Test
    fun `a tap while a change is on its way is kept for the next send`() {
        val sent = JsonObject(mapOf(WatchSettings.change("ambient", true)))
        // ambient switched off again, and speak changed, while the first went home
        val now = JsonObject(mapOf(WatchSettings.change("ambient", false), WatchSettings.change("speak", false)))
        assertEquals(now, WatchSettings.unsent(now, sent))
        assertEquals(JsonObject(emptyMap()), WatchSettings.unsent(sent, sent))
    }

    @Test
    fun `the console's change is taken but for what the watch changed and hasn't sent`() {
        val theirs = Shared(speak = false, followUps = true, voice = "en-us-x-iob-network", ambient = true)
        val mine = Shared(speak = true, followUps = false, voice = null, ambient = false)
        // the watch switched listening off while offline; the console changed the voice
        assertEquals(theirs.copy(ambient = false), WatchSettings.merged(theirs, mine, setOf("ambient")))
        assertEquals(theirs, WatchSettings.merged(theirs, mine, emptySet()))
    }

    @Test
    fun `the first sync sends the watch's settings for any never set, besides its changes`() {
        val mine = Shared(speak = false, followUps = false, voice = "en-gb-x-gba-network", ambient = true)
        val changes = JsonObject(mapOf(WatchSettings.change("speak", false)))
        assertEquals(
            """{"watch":{"speak":false},"unset":{"speak":false,"follow_ups":false,"voice":"en-gb-x-gba-network","ambient":true,"hearing":"worker","speaking":"worker","worker_voice":null,"wake":false,"wake_words":["Bitty"],"second_language":null,"voice_second":null,"worker_voice_second":null,"only_me":false,"pages":["chat","agents"],"paused":false}}""",
            WatchSettings.body(changes, mine).toString(),
        )
        assertEquals("""{"watch":{}}""", WatchSettings.body(JsonObject(emptyMap()), null).toString())
    }

    @Test
    fun `her names come from the console, Bitty until it says`() {
        val named = WatchSettings.parse(
            """{"watch": {"speak": true, "follow_ups": false, "voice": null, "ambient": false, "wake": true, "wake_words": ["Bitty", "hey nova"]}, "changed_at": null}""",
        ).settings
        assertEquals(true to listOf("Bitty", "hey nova"), named.wake to named.wakeWords)
        assertEquals(named, WatchSettings.parse("""{"watch": ${WatchSettings.toJson(named)}}""").settings)
        assertEquals(listOf("Bitty", "hey nova"), WatchSettings.names(WatchSettings.names(named.wakeWords)))
    }

    @Test
    fun `a second language, its voices and the pages' order come and go with the rest`() {
        val read = WatchSettings.parse(
            """{"watch": {"speak": true, "follow_ups": false, "voice": null, "ambient": false, "second_language": "hi", "voice_second": "hi-in-x-hic-network", "worker_voice_second": null, "pages": ["openchamber"]}}""",
        ).settings
        assertEquals(listOf("hi", "hi-in-x-hic-network", null), listOf(read.secondLanguage, read.voiceSecond, read.workerVoiceSecond))
        // a server from before the Agents page says OpenChamber's
        assertEquals(listOf("agents"), read.pages)
        assertEquals(read, WatchSettings.parse("""{"watch": ${WatchSettings.toJson(read)}}""").settings)
    }

    @Test
    fun `a pause comes and goes with the rest, and keeps every other setting as it was`() {
        val paused = WatchSettings.parse(
            """{"watch": {"speak": true, "follow_ups": true, "voice": null, "ambient": true, "wake": true, "paused": true}}""",
        ).settings
        assertEquals(listOf(true, true, true, true), listOf(paused.paused, paused.ambient, paused.wake, paused.followUps))
        assertEquals(paused, WatchSettings.parse("""{"watch": ${WatchSettings.toJson(paused)}}""").settings)
        // paused on the watch while the console turned listening all day off: both stand
        val theirs = paused.copy(paused = false, ambient = false)
        assertEquals(theirs.copy(paused = true), WatchSettings.merged(theirs, paused, setOf("paused")))
    }

    @Test
    fun `a server older than the watch is sent only the settings it knows`() {
        val older = WatchSettings.parse("""{"watch": {"speak": true, "follow_ups": false, "voice": null, "ambient": false}}""")
        assertEquals(setOf("speak", "follow_ups", "voice", "ambient"), older.knows)
        val mine = Shared(speak = false, followUps = false, voice = null, ambient = true, wake = true)
        assertEquals(
            """{"watch":{},"unset":{"speak":false,"follow_ups":false,"voice":null,"ambient":true}}""",
            WatchSettings.body(JsonObject(emptyMap()), mine, older.knows).toString(),
        )
    }
}
