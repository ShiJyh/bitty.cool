package cool.bitty.watch

import cool.bitty.watch.server.Connected
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class MicGateTest {
    private val everythingOn = Talk(ambient = true, wake = true, wakeWords = listOf("Bitty", "Biddy"), hearOn = WORKER)

    @Test
    fun `brought back while paused, the background microphone listens for nothing`() {
        val restored = MicGate.background(everythingOn.copy(paused = true))
        assertFalse(restored.allDay)
        assertNull(restored.names)
        assertFalse(restored.wanted)
    }

    @Test
    fun `brought back unpaused, it listens all day and for her names as before`() {
        val restored = MicGate.background(everythingOn)
        assertTrue(restored.allDay)
        assertEquals(listOf("Bitty", "Biddy"), restored.names)
        assertEquals(MicGate.Background(allDay = false, names = null), MicGate.background(Talk()))
    }

    @Test
    fun `her names need the worker's ears, as when she's opened`() {
        // the watch's own recognizer can't confirm a call
        assertNull(MicGate.background(everythingOn.copy(hearOn = WATCH)).names)
        // a server that said it has no worker
        assertNull(MicGate.background(everythingOn.copy(connected = Connected(known = true))).names)
        // all day still listens without them
        assertTrue(MicGate.background(everythingOn.copy(hearOn = WATCH)).allDay)
    }

    @Test
    fun `nothing of her own opens the microphone while paused`() {
        assertFalse(MicGate.mayCapture(Talk(paused = true)))
        assertTrue(MicGate.mayCapture(Talk()))
    }

    @Test
    fun `learning the voice is refused while paused`() = runTest {
        var paused = true
        val reading = MicGate.Capture { paused }
        var opened = false
        assertNull(reading.run { opened = true; byteArrayOf(1) })
        assertFalse(opened)
        paused = false
        assertEquals(1, reading.run { byteArrayOf(1) }?.size)
    }

    @Test
    fun `Pause while a sentence is read ends it, and nothing is kept`() = runTest {
        val reading = MicGate.Capture { false }
        val started = CompletableDeferred<Unit>()
        var closed = false
        val heard = async {
            reading.run<ByteArray> {
                started.complete(Unit)
                try {
                    awaitCancellation()
                } finally {
                    closed = true
                }
            }
        }
        runCurrent()
        assertTrue(started.isCompleted)
        reading.pause()
        assertNull(heard.await())
        assertTrue(closed)
    }

    @Test
    fun `a reader that goes away stays gone, not paused`() = runTest {
        val reading = MicGate.Capture { false }
        val heard = async { reading.run<ByteArray> { awaitCancellation() } }
        runCurrent()
        heard.cancel()
        runCurrent()
        assertTrue(heard.isCancelled)
    }
    @Test
    fun `watch with no recognizer uses server even after server cooldown`() {
        val ready = Connected(known = true, worker = true)
        val unavailable = Connected(known = true, worker = false)
        assertTrue(MicGate.useWorkerForTap(ready, nativeAvailable = false, selectedWorker = false, workerReady = false))
        assertFalse(MicGate.useWorkerForTap(unavailable, nativeAvailable = false, selectedWorker = true, workerReady = true))
        assertFalse(MicGate.useWorkerForTap(ready, nativeAvailable = true, selectedWorker = false, workerReady = true))
        assertTrue(MicGate.useWorkerForTap(ready, nativeAvailable = true, selectedWorker = true, workerReady = true))
    }
}
