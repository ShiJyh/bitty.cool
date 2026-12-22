package cool.bitty.watch

import cool.bitty.watch.voice.pcmHasSignal
import kotlinx.coroutines.async
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class VoiceDraftTest {
    @Test fun releaseAuthorizesRecognition() = runTest {
        val hold = VoiceHold()
        assertTrue(hold.active)
        val released = async { hold.awaitRelease() }
        hold.release()
        assertFalse(hold.active)
        assertTrue(released.await())
        assertFalse(hold.cancelled)
    }

    @Test fun cancelledGestureNeverAuthorizesRecognition() = runTest {
        val hold = VoiceHold()
        val released = async { hold.awaitRelease() }
        hold.cancel()
        hold.release()
        assertTrue(hold.cancelled)
        assertFalse(released.await())
    }

    @Test fun cancellationAfterReleaseStillInvalidatesTheDraft() = runTest {
        val hold = VoiceHold()
        hold.release()
        hold.cancel()
        assertFalse(hold.awaitRelease())
    }

    @Test fun digitalSilenceDoesNotReachTheRecognizer() {
        assertFalse(pcmHasSignal(ByteArray(32_000)))
        // PCM16 little-endian, steady low noise below threshold
        assertFalse(pcmHasSignal(ByteArray(32_000) { if (it % 2 == 0) 40 else 0 }))
        // 100 samples well above threshold
        val audible = ByteArray(32_000)
        repeat(100) { audible[it * 2 + 1] = 2 }
        assertTrue(pcmHasSignal(audible))
        val negative = ByteArray(32_000)
        repeat(100) { negative[it * 2 + 1] = -2 }
        assertTrue(pcmHasSignal(negative))
    }
}
