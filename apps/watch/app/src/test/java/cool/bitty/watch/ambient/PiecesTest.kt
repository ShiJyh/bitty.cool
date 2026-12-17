package cool.bitty.watch.ambient

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PiecesTest {
    private val chunk = Recorder.CHUNK_MS.toLong()

    /** Feeds chunks heard from `from` on, voiced or not; what changed at each. */
    private fun Pieces.hear(from: Long, voices: List<Boolean>): List<Pieces.Change?> =
        voices.mapIndexed { i, voiced -> heard(ByteArray(1), voiced, from + (i + 1) * chunk) }

    @Test
    fun `quiet keeps nothing`() {
        val pieces = Pieces()
        assertEquals(List(50) { null }, pieces.hear(0, List(50) { false }))
    }

    @Test
    fun `a piece begins at the first voice, with the second before it`() {
        val pieces = Pieces()
        pieces.hear(0, List(20) { false })
        val begin = pieces.heard(ByteArray(1), true, 21 * chunk) as Pieces.Change.Begin
        assertEquals(Pieces.LEAD_MS / Recorder.CHUNK_MS, begin.lead.size)
        // the lead's first chunk began where the piece does
        assertEquals(21 * chunk - (begin.lead.size + 1) * chunk, begin.at)
    }

    @Test
    fun `a piece ends after a while without a voice, and the next begins afresh`() {
        val pieces = Pieces()
        pieces.heard(ByteArray(1), true, chunk)
        val quietChunks = (Pieces.QUIET_MS / chunk).toInt()
        val changes = pieces.hear(chunk, List(quietChunks) { false })
        assertEquals(Pieces.Change.End, changes.last())
        assertEquals(List(quietChunks - 1) { null }, changes.dropLast(1))
        assertEquals(true, pieces.heard(ByteArray(1), true, (quietChunks + 2) * chunk) is Pieces.Change.Begin)
    }

    @Test
    fun `talk that goes on is cut into pieces of at most ten minutes`() {
        val pieces = Pieces()
        val begin = pieces.heard(ByteArray(1), true, chunk) as Pieces.Change.Begin
        val changes = pieces.hear(chunk, List((Pieces.LONGEST_MS / chunk).toInt() + 1) { true })
        val next = changes.filterIsInstance<Pieces.Change.Next>().single()
        assertEquals(begin.at + Pieces.LONGEST_MS, next.at)
        assertNull(changes.firstOrNull { it is Pieces.Change.End })
    }
}
