package cool.bitty.watch.face

import android.graphics.ImageDecoder
import android.graphics.drawable.AnimatedImageDrawable
import android.widget.ImageView
import android.view.View
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import java.nio.ByteBuffer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Optional private asset injected into a personal APK after the public build.
 * The source tree and reproducible public APK intentionally contain no avatar.
 * Fail closed to the stock face if absent, malformed, static or too large. */
@Composable
internal fun rememberPersonalFace(): AnimatedImageDrawable? {
    val context = LocalContext.current.applicationContext
    val face by produceState<AnimatedImageDrawable?>(null, context) {
        value = withContext(Dispatchers.IO) {
            runCatching {
                val bytes = context.assets.open("personal_face.gif").use { it.readNBytes(4_000_001) }
                if (bytes.size !in 6..4_000_000 || !bytes.copyOfRange(0, 3).contentEquals("GIF".toByteArray())) return@runCatching null
                ImageDecoder.decodeDrawable(ImageDecoder.createSource(ByteBuffer.wrap(bytes))) { decoder, info, _ ->
                    require(info.size.width == 480 && info.size.height == 480) { "expected a square 480px avatar" }
                    decoder.setTargetSize(480, 480)
                } as? AnimatedImageDrawable
            }.getOrNull()
        }
    }
    return face
}

/** Stops the GIF when covered, another pager page is active, or the Activity
 * isn't resumed. The ambient clock still uses the original low-power face. */
@Composable
internal fun PersonalFace(drawable: AnimatedImageDrawable, active: Boolean, modifier: Modifier = Modifier) {
    val owner = LocalLifecycleOwner.current
    var resumed by remember(owner) { mutableStateOf(owner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) }
    DisposableEffect(owner, drawable) {
        val observer = LifecycleEventObserver { _, _ ->
            resumed = owner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)
            if (!resumed) drawable.stop()
        }
        owner.lifecycle.addObserver(observer)
        onDispose {
            owner.lifecycle.removeObserver(observer)
            drawable.stop()
        }
    }
    AndroidView(
        factory = { context -> ImageView(context).apply {
            scaleType = ImageView.ScaleType.FIT_CENTER
            isClickable = false
            isFocusable = false
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        } },
        modifier = modifier,
        update = { view ->
            if (view.drawable !== drawable) view.setImageDrawable(drawable)
            drawable.repeatCount = AnimatedImageDrawable.REPEAT_INFINITE
            if (active && resumed) {
                if (!drawable.isRunning) drawable.start()
            } else drawable.stop()
        },
    )
}
