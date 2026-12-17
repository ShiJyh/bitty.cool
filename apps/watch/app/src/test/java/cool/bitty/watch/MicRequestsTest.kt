package cool.bitty.watch

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.async
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class MicRequestsTest {
    @Test
    fun `Pause after a restart, before home answers, stops her name too`() {
        // brought back by Android with only her name on; Bitty has asked nothing yet
        val requests = MicRequests()
        requests.restore(MicGate.background(Talk(wake = true, hearOn = WORKER)))
        assertEquals(DEFAULT_NAMES, requests.names)
        // Pause comes from the console: no names now, and that's a change to make
        assertTrue(requests.listenFor(MicGate.names(Talk(wake = true, hearOn = WORKER, paused = true))))
        assertNull(requests.names)
        assertFalse(requests.wanted)
    }

    @Test
    fun `Pause clears whatever the microphone is asked for`() {
        val requests = MicRequests()
        requests.restore(MicGate.Background(allDay = true, names = listOf("Bitty")))
        requests.clear()
        assertFalse(requests.listening)
        assertNull(requests.names)
        assertFalse(requests.wanted)
    }

    @Test
    fun `names already asked for aren't asked again`() {
        val requests = MicRequests()
        assertTrue(requests.listenFor(listOf("Bitty")))
        assertFalse(requests.listenFor(listOf("Bitty")))
        assertTrue(requests.listenFor(null))
        assertFalse(requests.listenFor(null))
    }

    @Test
    fun `a capture ended while the recorder lets go doesn't hold the microphone for good`() = runTest {
        val requests = MicRequests()
        var stopped = 0
        val freed = CompletableDeferred<Unit>()
        val holding = async { requests.hold(onHeld = { stopped++ }) { freed.await() } }
        runCurrent()
        assertTrue(requests.held)
        assertEquals(1, stopped)
        // Pause ends enrollment while it waits
        holding.cancel()
        runCurrent()
        assertTrue(holding.isCancelled)
        assertFalse(requests.held)
    }

    @Test
    fun `held until released, once`() = runTest {
        val requests = MicRequests()
        var stopped = 0
        requests.hold(onHeld = { stopped++ }) {}
        requests.hold(onHeld = { stopped++ }) {}
        assertTrue(requests.held)
        assertEquals(1, stopped)
        assertTrue(requests.release())
        assertFalse(requests.release())
        assertFalse(requests.held)
    }
}
