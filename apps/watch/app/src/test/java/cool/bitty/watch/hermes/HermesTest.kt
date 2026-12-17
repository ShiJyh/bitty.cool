package cool.bitty.watch.hermes

import java.io.IOException
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.runBlocking
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import okhttp3.OkHttpClient
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test

class HermesTest {
    private val server = MockWebServer()
    private lateinit var hermes: Hermes

    @Before
    fun start() {
        server.start()
        hermes = Hermes(OkHttpClient(), server.url("/"), "a-key-of-sixteen-chars", "bitty-watch-test", retryMs = 1, recoverMs = 50)
    }

    @After
    fun stop() {
        server.close()
    }

    @Test
    fun `a run is started in the watch's conversation`() = runBlocking {
        server.enqueue(json("""{"run_id": "run_1", "status": "started", "replayed": false}"""))

        assertEquals("run_1", hermes.start("what's the weather?"))

        val request = server.takeRequest()
        assertEquals("/v1/runs", request.url.encodedPath)
        assertEquals("Bearer a-key-of-sixteen-chars", request.headers["Authorization"])
        assertEquals("bitty-watch-test", request.headers["X-Hermes-Session-Key"])
        assertEquals("""{"input":"what's the weather?"}""", request.body?.utf8())
    }

    @Test
    fun `events stream until the run completes`() = runBlocking {
        // as Hermes v0.23.4 sends them
        val stream = """
            : open

            id: 0
            data: {"event": "tool.started", "run_id": "run_1", "tool": "terminal", "preview": "date", "seq": 0}

            id: 1
            data: {"event": "message.delta", "run_id": "run_1", "delta": "po", "seq": 1}

            : keepalive

            id: 2
            data: {"event": "message.delta", "run_id": "run_1", "delta": "ng", "seq": 2}

            id: 3
            data: {"event": "run.completed", "run_id": "run_1", "output": "pong", "completed": true, "seq": 3}

            : stream closed

        """.trimIndent()
        server.enqueue(sse(stream))

        val events = hermes.events("run_1").toList()

        assertEquals(
            listOf(RunEvent.Delta("po"), RunEvent.Delta("ng"), RunEvent.Completed("pong")),
            events,
        )
        assertEquals("/v1/runs/run_1/events", server.takeRequest().url.encodedPath)
    }

    @Test
    fun `a stream that drops is picked up where it was`() = runBlocking {
        val first = """
            id: 1
            data: {"event": "message.delta", "delta": "po"}

            id: 2
            data: {"event": "message.delta", "delta": "ng"}

        """.trimIndent() + "\n"
        val rest = """
            id: 3
            data: {"event": "run.completed", "output": "pong"}

        """.trimIndent() + "\n"
        server.enqueue(sse(first))
        server.enqueue(json("""{"run_id": "run_1", "status": "running"}"""))
        server.enqueue(sse(rest))

        val events = hermes.events("run_1").toList()

        assertEquals(listOf(RunEvent.Delta("po"), RunEvent.Delta("ng"), RunEvent.Completed("pong")), events)
        server.takeRequest()
        assertEquals("/v1/runs/run_1", server.takeRequest().url.encodedPath)
        assertEquals("2", server.takeRequest().headers["Last-Event-ID"])
    }

    @Test
    fun `a stream that drops during a tool is picked up after the last event, used or not`() = runBlocking {
        // a long tool sends nothing the watch shows: its events' ids still count
        server.enqueue(sse("id: 7\ndata: {\"event\": \"tool.started\", \"tool\": \"terminal\"}\n\n"))
        server.enqueue(MockResponse.Builder().code(502).body("Hermes is restarting").build())
        server.enqueue(sse("id: 8\ndata: {\"event\": \"run.completed\", \"output\": \"done\"}\n\n"))

        assertEquals(listOf(RunEvent.Completed("done")), hermes.events("run_1").toList())
        server.takeRequest()
        server.takeRequest()
        assertEquals("7", server.takeRequest().headers["Last-Event-ID"])
    }

    @Test
    fun `a stream that never opened is tried again, the run going on at home`() = runBlocking {
        server.enqueue(MockResponse.Builder().code(503).body("no Hermes for a moment").build())
        server.enqueue(MockResponse.Builder().code(503).body("no Hermes for a moment").build())
        server.enqueue(sse("id: 1\ndata: {\"event\": \"run.completed\", \"output\": \"pong\"}\n\n"))

        assertEquals(listOf(RunEvent.Completed("pong")), hermes.events("run_1").toList())
    }

    @Test
    fun `a run whose stream Hermes no longer keeps gives its stored outcome`() = runBlocking {
        val first = "id: 1\ndata: {\"event\": \"message.delta\", \"delta\": \"po\"}\n\n"
        server.enqueue(sse(first))
        server.enqueue(json("""{"run_id": "run_1", "status": "completed", "output": "pong"}"""))

        val events = hermes.events("run_1").toList()

        assertEquals(listOf(RunEvent.Delta("po"), RunEvent.Completed("pong")), events)
    }

    @Test
    fun `a refused stream is a refusal, not tried again`() = runBlocking {
        server.enqueue(MockResponse.Builder().code(401).body("""{"error": "invalid key"}""").build())

        try {
            hermes.events("run_1").toList()
            fail("expected HermesRefused")
        } catch (refused: HermesRefused) {
            assertEquals(401, refused.status)
        }
    }

    @Test
    fun `a refused key is told apart from an unreachable home`() = runBlocking {
        server.enqueue(MockResponse.Builder().code(401).body("""{"error": "invalid key"}""").build())

        try {
            hermes.start("hi")
            fail("expected HermesRefused")
        } catch (refused: HermesRefused) {
            assertEquals(401, refused.status)
        }
    }

    @Test
    fun `an answer that isn't a run is a failure to reach home, not a crash`() = runBlocking {
        // e.g. a captive portal or a proxy's error page, with a 200
        server.enqueue(MockResponse.Builder().setHeader("Content-Type", "text/html").body("<html>sign in to Wi-Fi</html>").build())

        try {
            hermes.start("hi")
            fail("expected IOException")
        } catch (_: IOException) {
        }
    }

    @Test
    fun `an event stream that isn't one is a failure to reach home, not a crash`() = runBlocking {
        val impatient = Hermes(OkHttpClient(), server.url("/"), "a-key-of-sixteen-chars", "bitty-watch-test", retryMs = 1, recoverMs = 0)
        // the stream, then the run's outcome: both a captive portal's page
        repeat(2) {
            server.enqueue(MockResponse.Builder().setHeader("Content-Type", "text/html").body("<html>sign in to Wi-Fi</html>").build())
        }

        try {
            impatient.events("run_1").toList()
            fail("expected IOException")
        } catch (_: IOException) {
        }
    }

    @Test
    fun `a long answer read slowly still ends`() = runBlocking {
        val deltas = (1..300).joinToString("") { """data: {"event": "message.delta", "delta": "x"}""" + "\n\n" }
        val stream = deltas + """data: {"event": "run.completed", "output": "done"}""" + "\n\n"
        server.enqueue(sse(stream))

        val events = hermes.events("run_1").onEach { delay(1) }.toList()

        assertEquals(301, events.size)
        assertEquals(RunEvent.Completed("done"), events.last())
    }

    @Test
    fun `an approval request says what Hermes wants to do, and its answer is seen`() {
        assertEquals(
            RunEvent.Approval(
                requestId = "abc123",
                generation = null,
                description = "delete the old backups",
                command = "rm -r /backups/old",
                choices = listOf("once", "session", "deny"),
                timeoutSeconds = 60,
            ),
            RunEvent.parse(
                """{"event": "approval.request", "request_id": "abc123", "command": "rm -r /backups/old",
                "description": "delete the old backups", "choices": ["once", "session", "deny"], "timeout_s": 60}""",
            ),
        )
        assertEquals(RunEvent.Answered(null), RunEvent.parse("""{"event": "approval.responded", "choice": "once"}"""))
        assertEquals(RunEvent.Answered(null), RunEvent.parse("""{"event": "approval.settled"}"""))
    }

    @Test
    fun `a settled approval closes only the one it names`() {
        val older = RunEvent.parse("""{"event": "approval.settled", "request_id": "older", "choice": "deny"}""") as RunEvent.Answered
        assertEquals("older", older.requestId)
        // the settling of an older approval leaves a newer one showing
        assertEquals(false, older.closes("newer"))
        assertEquals(true, older.closes("older"))
        // a gateway with session authority names it by prompt_id
        val prompt = RunEvent.parse("""{"event": "approval.responded", "prompt_id": "p1"}""") as RunEvent.Answered
        assertEquals(true, prompt.closes("p1"))
        assertEquals(false, prompt.closes("p2"))
        // naming none, as Hermes may: whichever is shown
        val unnamed = RunEvent.parse("""{"event": "approval.settled"}""") as RunEvent.Answered
        assertEquals(true, unnamed.closes("newer"))
    }

    @Test
    fun `an approval is answered for its run and request`() = runBlocking {
        server.enqueue(json("""{"object": "hermes.run.approval_response", "run_id": "run_1", "choice": "once", "resolved": 1}"""))
        val approval = RunEvent.parse("""{"event": "approval.request", "request_id": "abc123", "choices": ["once", "deny"]}""") as RunEvent.Approval

        hermes.approve("run_1", approval, "once")

        val request = server.takeRequest()
        assertEquals("/v1/runs/run_1/approval", request.url.encodedPath)
        assertEquals("""{"request_id":"abc123","choice":"once"}""", request.body?.utf8())
    }

    @Test
    fun `with session authority the answer carries the prompt and its generation`() = runBlocking {
        // as a gateway with session authority sends it
        server.enqueue(json("""{"run_id": "run_1", "status": "resolved", "prompt_id": "70fd"}"""))
        val approval = RunEvent.parse(
            """{"event": "approval.request", "kind": "approval", "prompt_id": "70fd", "execution_generation": 2,
            "command": "rm -rf /tmp/x", "description": "delete in root path", "choices": ["once", "deny", "session", "always"]}""",
        ) as RunEvent.Approval

        hermes.approve("run_1", approval, "deny")

        assertEquals("""{"request_id":"70fd","execution_generation":2,"choice":"deny"}""", server.takeRequest().body?.utf8())
    }

    @Test
    fun `failed runs carry their error and events the watch doesn't use are skipped`() {
        assertEquals(
            RunEvent.Failed("model timed out"),
            RunEvent.parse("""{"event": "run.failed", "error": "model timed out"}"""),
        )
        assertEquals(RunEvent.Failed("cancelled"), RunEvent.parse("""{"event": "run.cancelled"}"""))
        assertNull(RunEvent.parse("""{"event": "reasoning.delta", "delta": "hmm"}"""))
        assertNull(RunEvent.parse("""{"event": "tool.started", "tool": "terminal"}"""))
    }

    private fun sse(body: String) = MockResponse.Builder().setHeader("Content-Type", "text/event-stream").body(body).build()

    private fun json(body: String) = MockResponse.Builder().setHeader("Content-Type", "application/json").body(body).build()
}
