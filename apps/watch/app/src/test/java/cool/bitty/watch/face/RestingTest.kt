package cool.bitty.watch.face

import cool.bitty.watch.Thanks
import java.time.LocalTime
import org.junit.Assert.assertEquals
import org.junit.Test

class RestingTest {
    private val night = Manifest.Night(from = 23, until = 7, brightness = 0.55)

    @Test
    fun `idle by day, sleepy at night and on a low battery`() {
        assertEquals(Mood.Idle, resting(night, LocalTime.of(14, 0), batteryLow = false))
        assertEquals(Mood.Sleepy, resting(night, LocalTime.of(23, 30), batteryLow = false))
        assertEquals(Mood.Sleepy, resting(night, LocalTime.of(6, 59), batteryLow = false))
        assertEquals(Mood.Idle, resting(night, LocalTime.of(7, 0), batteryLow = false))
        assertEquals(Mood.Sleepy, resting(night, LocalTime.of(14, 0), batteryLow = true))
        assertEquals(Mood.Idle, resting(null, LocalTime.of(2, 0), batteryLow = false))
    }

    @Test
    fun `thanks are heard, other words aren't`() {
        listOf("Thanks!", "thank you Bitty", "Love you", "well done", "you're the best").forEach {
            assertEquals(it, true, Thanks.said(it))
        }
        listOf("What time is it?", "turn off the lights", "Thanksgiving dinner").forEach {
            assertEquals(it, false, Thanks.said(it))
        }
    }
}
