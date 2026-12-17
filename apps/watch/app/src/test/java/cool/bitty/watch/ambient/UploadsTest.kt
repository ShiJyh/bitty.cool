package cool.bitty.watch.ambient

import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class UploadsTest {
    @get:Rule
    val folder = TemporaryFolder()

    private fun piece(name: String, bytes: Int) = folder.root.resolve(name).apply { writeBytes(ByteArray(bytes)) }

    @Test
    fun `finished pieces are sent oldest first, never one still being written`() {
        val older = piece("1796000000000.ogg", 10)
        val newer = piece("1796000600000.ogg", 10)
        piece("1796001200000.ogg.part", 10)
        piece("notes.txt", 10)
        assertEquals(listOf(older, newer), Uploads.waiting(folder.root))
    }

    @Test
    fun `when home is out of reach too long the oldest pieces go first`() {
        piece("1796000000000.ogg", 100)
        val kept = piece("1796000600000.ogg", 100)
        val recording = piece("1796001200000.ogg.part", 100)
        Uploads.trim(folder.root, maxBytes = 150)
        assertEquals(listOf(kept), Uploads.waiting(folder.root))
        assertEquals(true, recording.exists())
    }

    @Test
    fun `a piece home refuses for good is let go, one it can't take now waits`() {
        assertEquals(Uploads.Sent.Kept, Uploads.answered(200))
        assertEquals(Uploads.Sent.Refused, Uploads.answered(413))
        assertEquals(Uploads.Sent.Refused, Uploads.answered(400))
        // unpaired: kept for that server; no database yet; an older server; home's trouble
        for (code in listOf(401, 404, 503, 502, 429)) assertEquals(code.toString(), Uploads.Sent.Later, Uploads.answered(code))
    }
}
