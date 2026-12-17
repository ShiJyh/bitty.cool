package cool.bitty.watch.face

import androidx.compose.ui.unit.IntOffset
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ManifestTest {
    // what bitty-face-export wrote for the watch
    private val manifest = Manifest.parse(File("src/main/assets/face/face.json").readText())

    @Test
    fun `every mood the watch shows was exported`() {
        for (mood in Mood.entries) {
            val loop = manifest.loop(mood)
            assertEquals("${mood.key}.png", loop.sheet)
            assertEquals(6_000L, manifest.loopMs(mood))
        }
    }

    @Test
    fun `the watch plays the round export, cut to a circle wherever it is drawn`() {
        assertTrue(manifest.round)
    }

    @Test
    fun `frames follow the clock and loop`() {
        assertEquals(0, manifest.frame(Mood.Idle, 0))
        assertEquals(0, manifest.frame(Mood.Idle, manifest.frameMs - 1L))
        assertEquals(1, manifest.frame(Mood.Idle, manifest.frameMs.toLong()))
        assertEquals(0, manifest.frame(Mood.Idle, manifest.loopMs(Mood.Idle)))
    }

    @Test
    fun `tiles run across the sheet in rows`() {
        val size = manifest.size
        assertEquals(IntOffset(0, 0), manifest.tile(0))
        assertEquals(IntOffset(size, 0), manifest.tile(1))
        assertEquals(IntOffset(0, size), manifest.tile(manifest.columns))
    }
}
