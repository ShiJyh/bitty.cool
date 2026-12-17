package cool.bitty.watch.server

import kotlinx.coroutines.runBlocking
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import okhttp3.OkHttpClient
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test

class PairingTest {
    private val server = MockWebServer()
    private val pairing = Pairing(OkHttpClient())

    @Before
    fun start() = server.start()

    @After
    fun stop() = server.close()

    @Test
    fun `an address is https whatever was typed, and nothing else is taken`() {
        assertEquals("https://bitty.example.com/", Pairing.address(" bitty.example.com/ ").toString())
        assertEquals("https://bitty.example.com:8443/", Pairing.address("https://bitty.example.com:8443/console").toString())
        assertNull(Pairing.address("http://bitty.example.com"))
        assertNull(Pairing.address(""))
        // only a debug build, and only the emulator's host
        assertNull(Pairing.address("http://10.0.2.2:8650"))
        assertEquals("http://10.0.2.2:8650/", Pairing.address("http://10.0.2.2:8650", debuggable = true).toString())
    }

    @Test
    fun `the key stays on the watch and only its digest is sent`() = runBlocking {
        server.enqueue(MockResponse.Builder().body("""{"code": "123456", "until": 1}""").build())
        val key = Pairing.newKey()
        assertTrue(key.length >= 40)

        val asked = pairing.ask(server.url("/"), "Test watch", key)

        assertEquals(Pairing.Asked.Code("123456"), asked)
        val sent = server.takeRequest()
        assertEquals("/v1/pair", sent.url.encodedPath)
        val body = sent.body!!.utf8()
        assertTrue(Pairing.digest(key) in body)
        assertTrue(key !in body)
    }

    @Test
    fun `a closed pairing says why`() = runBlocking {
        server.enqueue(MockResponse.Builder().code(403).body("pairing isn't open: open it in the console").build())
        try {
            pairing.ask(server.url("/"), "Test watch", Pairing.newKey())
            fail("expected Refused")
        } catch (refused: Pairing.Refused) {
            assertEquals(403, refused.status)
            assertTrue("isn't open" in refused.message.orEmpty())
        }
    }

    @Test
    fun `the watch asks with its key until it's paired`() = runBlocking {
        server.enqueue(MockResponse.Builder().body("""{"paired": false}""").build())
        server.enqueue(MockResponse.Builder().body("""{"paired": true}""").build())
        server.enqueue(MockResponse.Builder().code(404).body("expired").build())
        val key = Pairing.newKey()

        assertEquals(Pairing.Status.Waiting, pairing.status(server.url("/"), key))
        assertEquals(Pairing.Status.Paired, pairing.status(server.url("/"), key))
        assertEquals(Pairing.Status.Gone, pairing.status(server.url("/"), key))
        assertEquals("Bearer $key", server.takeRequest().headers["Authorization"])
    }

    @Test
    fun `hello says what's connected, and the key its pushes are signed with`() {
        val hello = Hello.parse(
            """{"protocols": [1], "watch": "watch-1a2b", "connected": {"hermes": true, "openchamber": false, "worker": true, "listening": true},
            "push": {"vapid": "BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"}}""",
        )
        assertTrue(hello.speaks)
        // a server from before OpenClaw doesn't name its assistant: Hermes it is
        assertEquals(Connected(hermes = true, assistant = "hermes", worker = true, listening = true, known = true), hello.connected)
        // kept across starts, so a cold start knows before the server answers
        assertEquals(hello.connected, Connected.decode(hello.connected.encode()))
        assertTrue(!Connected.decode(null).known)
        assertEquals("BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8", hello.vapid)
        assertEquals("watch-1a2b", hello.watch)
        val older = Hello.parse("""{"protocols": [7], "connected": {}, "push": null}""")
        assertTrue(!older.speaks && older.vapid == null)
        // a server from before Claude Code and Codex says only OpenChamber
        val chamber = Hello.parse("""{"protocols": [1], "connected": {"openchamber": true}}""")
        assertTrue(chamber.connected.agents)
        assertTrue(Connected.decode("hermes,openchamber").agents)
    }

    @Test
    fun `the assistant is called by its name, and the name is kept across starts`() {
        val hello = Hello.parse("""{"protocols": [1], "connected": {"hermes": true, "assistant": "openclaw"}, "push": null}""")
        assertEquals("openclaw", hello.connected.assistant)
        assertEquals("OpenClaw", hello.connected.assistantName)
        assertEquals(hello.connected, Connected.decode(hello.connected.encode()))
        val none = Hello.parse("""{"protocols": [1], "connected": {"hermes": false, "assistant": null}, "push": null}""")
        assertEquals(null, none.connected.assistant)
        assertEquals(none.connected, Connected.decode(none.connected.encode()))
    }
}
