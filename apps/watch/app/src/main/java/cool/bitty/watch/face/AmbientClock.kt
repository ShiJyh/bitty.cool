package cool.bitty.watch.face

import android.graphics.Bitmap
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.unit.IntOffset
import java.time.LocalTime
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * The screen while Bitty waits with the wrist down: her clock, still, in dim
 * LEDs on black, nudged a little each minute so no pixel stays lit for long.
 */
@Composable
fun AmbientClock(face: Face, time: LocalTime, modifier: Modifier = Modifier) {
    // read once while dimmed, off the main thread, not every minute
    val clock by produceState<Pair<IntArray, Int>?>(null, face) {
        value = withContext(Dispatchers.IO) { face.clockPixels() }
    }
    val (pixels, width) = clock ?: return
    val cells = face.manifest.size
    val minute = time.hour * 60 + time.minute
    val image = remember(pixels, minute) {
        val still = Clock.ambient(Clock.still(face.manifest, pixels, width, time), cells)
        Bitmap.createBitmap(still, cells, cells, Bitmap.Config.ARGB_8888).asImageBitmap()
    }
    LedImage(
        image = { image },
        cells = cells,
        modifier = modifier,
        shift = IntOffset((minute % 3 - 1) * BURN_IN_SHIFT, (minute / 3 % 3 - 1) * BURN_IN_SHIFT),
    )
}

private const val BURN_IN_SHIFT = 4 // screen pixels
