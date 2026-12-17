package cool.bitty.watch

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FollowUpTest {
    @Test
    fun `only a reply of the quiet answer alone lets an overheard follow-up pass`() {
        assertTrue(Overheard.mayBeQuiet(""))
        assertTrue(Overheard.mayBeQuiet(" ∅"))
        assertFalse(Overheard.mayBeQuiet("∅ means the empty set"))
        assertFalse(Overheard.mayBeQuiet("Rain is unlikely"))
        assertTrue(Overheard.isQuiet(" ∅\n"))
        assertFalse(Overheard.isQuiet("∅ means the empty set"))
        assertFalse(Overheard.isQuiet(""))
    }

    @Test
    fun `the arm is down only after the hand points down a moment`() {
        val lowering = Wrist.Lowering()
        // looking at the watch: the forearm level
        assertFalse(lowering.add(0, 1.2f))
        // a swing through isn't a drop
        assertFalse(lowering.add(100, -9.6f))
        assertFalse(lowering.add(300, 2.0f))
        // hanging at their side
        assertFalse(lowering.add(400, -9.7f))
        assertFalse(lowering.add(900, -9.5f))
        assertTrue(lowering.add(1000, -9.6f))
        // the hand up, to talk into the watch, isn't down
        assertFalse(Wrist.isDown(9.6f))
    }

    @Test
    fun `the hand's end of the forearm follows the wrist it's worn on`() {
        // left wrist, and Wear OS's default
        assertEquals(1f, Wrist.handward("0"))
        assertEquals(1f, Wrist.handward(null))
        // right wrist turned round puts the hand on the same side as the left's
        assertEquals(1f, Wrist.handward("3"))
        assertEquals(-1f, Wrist.handward("1"))
        assertEquals(-1f, Wrist.handward("2"))
    }
}
