package cool.bitty.watch

import android.os.Build
import androidx.compose.foundation.gestures.ScrollableState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.wear.compose.foundation.rotary.RotaryScrollableBehavior
import androidx.wear.compose.foundation.rotary.RotaryScrollableDefaults

/**
 * On API 34/35 Wear Compose initializes the rotary haptic constants as soon as
 * a list enters composition. Some Android watches (including Xiaomi Watch 6)
 * report FEATURE_WATCH but lack the optional Google Wear input framework.
 * Keep touch and rotary scrolling, omitting only the unsupported haptics.
 * API 36+ uses Android's platform scroll feedback instead of these constants.
 */
@Composable
internal fun compatibleRotaryBehavior(state: ScrollableState): RotaryScrollableBehavior {
    val haptics = remember { supportsRotaryHaptics(Build.VERSION.SDK_INT, ::checkWearHapticConstants) }
    return RotaryScrollableDefaults.behavior(state, hapticFeedbackEnabled = haptics)
}

internal fun supportsRotaryHaptics(sdk: Int, checkWearConstants: () -> Unit): Boolean {
    if (sdk >= 36 || sdk < 34) return true
    return try {
        checkWearConstants()
        true
    } catch (_: ReflectiveOperationException) {
        false
    } catch (_: LinkageError) {
        false
    } catch (_: SecurityException) {
        false
    }
}

private fun checkWearHapticConstants() {
    val constants = Class.forName("com.google.wear.input.WearHapticFeedbackConstants")
    // Guard every accessor used by the AndroidX Wear Compose 1.7 rotary provider.
    for (name in listOf("getScrollItemFocus", "getScrollTick", "getScrollLimit")) {
        constants.getMethod(name)
    }
}
