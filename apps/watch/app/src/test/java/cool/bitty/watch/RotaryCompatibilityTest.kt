package cool.bitty.watch

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RotaryCompatibilityTest {
    @Test fun missingWearFrameworkDisablesOnlyHaptics() {
        for (sdk in listOf(34, 35)) {
            assertFalse(supportsRotaryHaptics(sdk) { throw ClassNotFoundException() })
            assertFalse(supportsRotaryHaptics(sdk) { throw NoClassDefFoundError() })
            assertFalse(supportsRotaryHaptics(sdk) { throw NoSuchMethodException() })
            assertFalse(supportsRotaryHaptics(sdk) { throw SecurityException() })
        }
    }

    @Test fun supportedWearFrameworkKeepsHaptics() {
        assertTrue(supportsRotaryHaptics(34) {})
        assertTrue(supportsRotaryHaptics(35) {})
    }

    @Test fun platformHapticsDontRequireWearClasses() {
        assertTrue(supportsRotaryHaptics(36) { error("unexpected Google Wear reflection") })
        assertTrue(supportsRotaryHaptics(37) { error("unexpected Google Wear reflection") })
    }
}
