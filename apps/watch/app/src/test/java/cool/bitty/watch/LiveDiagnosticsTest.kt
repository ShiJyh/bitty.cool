package cool.bitty.watch

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class LiveDiagnosticsTest {
    @Test fun batteryEstimateOnlyAfterHalfHourOffCharger() {
        val start = LiveDiagnostics.Snapshot().withBattery(90, false, 1_000)
        assertNull(start.drainPerHour())
        assertNull(start.withBattery(88, false, 1_000 + 1_000_000).drainPerHour())
        assertEquals(2.0, start.withBattery(88, false, 3_601_000).drainPerHour()!!, 0.001)
        assertNull(start.withBattery(92, true, 3_601_000).drainPerHour())
        assertNull(start.withBattery(91, false, 3_601_000).drainPerHour())
    }
    @Test fun checksCountFailuresWithoutOverwritingLastSuccess() {
        val ok = LiveDiagnostics.Snapshot().result(true, 20, 100)
        val fail = ok.result(false, 40, 200)
        assertEquals(1, fail.ok)
        assertEquals(1, fail.fail)
        assertEquals(100L, fail.lastSuccessAt)
        assertEquals(40L, fail.lastLatencyMs)
    }
}
