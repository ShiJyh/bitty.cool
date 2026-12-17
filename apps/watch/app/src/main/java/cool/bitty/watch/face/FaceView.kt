package cool.bitty.watch.face

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameMillis
import androidx.compose.ui.Modifier
import kotlinx.coroutines.delay

/**
 * Plays a mood's loop, then `then`'s if given, as the site does, in LEDs (see
 * [LedImage]). A new mood starts from the top of its loop, on the face every
 * mood shares.
 */
@Composable
fun FaceView(face: Face, mood: Mood, modifier: Modifier = Modifier, then: Mood? = null) {
    var shown by remember { mutableStateOf(mood) }
    var frame by remember { mutableIntStateOf(0) }
    LaunchedEffect(face, mood, then) {
        // decoded off the main thread; the last frame stays up until they're ready
        face.prepare(mood)
        then?.let { face.prepare(it) }
        shown = mood
        frame = 0
        val manifest = face.manifest
        var start = withFrameMillis { it }
        while (true) {
            val elapsed = withFrameMillis { now ->
                var elapsed = now - start
                if (then != null && shown != then && elapsed >= manifest.loopMs(shown)) {
                    shown = then
                    start = now
                    elapsed = 0
                }
                frame = manifest.frame(shown, elapsed)
                elapsed
            }
            // asleep until the next frame is due, not woken by every vsync
            delay(manifest.frameMs - elapsed % manifest.frameMs)
        }
    }
    LedImage(
        image = { face.sheet(shown) },
        cells = face.manifest.size,
        modifier = modifier,
        from = { face.manifest.tile(frame) },
        round = face.manifest.round,
    )
}
