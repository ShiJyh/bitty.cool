package cool.bitty.watch

import android.content.Context
import android.os.BatteryManager
import androidx.core.content.edit
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import okhttp3.HttpUrl

/** Uses existing poll wakeups, never schedules additional network or battery work. */
internal object LiveDiagnostics {
    data class Snapshot(
        val batteryPct: Int? = null,
        val charging: Boolean = false,
        val sampleAt: Long = 0,
        val baselinePct: Int? = null,
        val baselineAt: Long = 0,
        val ok: Int = 0,
        val fail: Int = 0,
        val lastSuccessAt: Long = 0,
        val lastLatencyMs: Long? = null,
    ) {
        // Whole-device battery drain, NOT an app-specific power measurement.
        fun drainPerHour(): Double? {
            val hours = (sampleAt - baselineAt) / 3_600_000.0
            val start = baselinePct ?: return null
            val end = batteryPct ?: return null
            if (charging || hours < 0.5 || hours > 24 || end > start) return null
            return (start - end) / hours
        }

        fun withBattery(pct: Int?, plugged: Boolean, now: Long): Snapshot {
            if (pct == null || pct !in 0..100) return this
            val restart = plugged || charging || baselinePct == null ||
                pct > baselinePct || now < baselineAt || now - baselineAt > 24 * 3600_000L
            return copy(
                batteryPct = pct, charging = plugged, sampleAt = now,
                baselinePct = if (restart) pct else baselinePct,
                baselineAt = if (restart) now else baselineAt,
            )
        }

        fun result(success: Boolean, latencyMs: Long, now: Long): Snapshot = copy(
            ok = if (success) (ok + 1).coerceAtMost(MAX_COUNTER) else ok,
            fail = if (!success) (fail + 1).coerceAtMost(MAX_COUNTER) else fail,
            lastSuccessAt = if (success) now else lastSuccessAt,
            lastLatencyMs = latencyMs.coerceIn(0L, 120_000L),
        )
    }

    private const val MAX_COUNTER = 1_000_000_000
    private const val PREFS = "live_diagnostics"
    private val mutable = MutableStateFlow(Snapshot())
    val state = mutable.asStateFlow()
    private fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    fun sharing(context: Context) = prefs(context).getBoolean("sharing", context.packageName.endsWith(".watch6bg"))
    fun setSharing(context: Context, enabled: Boolean) = prefs(context).edit { putBoolean("sharing", enabled) }

    @Synchronized fun load(context: Context) {
        val p = prefs(context)
        mutable.value = Snapshot(
            batteryPct = p.getInt("battery", -1).takeIf { it in 0..100 },
            charging = p.getBoolean("charging", false),
            sampleAt = p.getLong("sample", 0),
            baselinePct = p.getInt("baseline", -1).takeIf { it in 0..100 },
            baselineAt = p.getLong("baseline_at", 0),
            ok = p.getInt("ok", 0).coerceIn(0, MAX_COUNTER),
            fail = p.getInt("fail", 0).coerceIn(0, MAX_COUNTER),
            lastSuccessAt = p.getLong("last_success", 0),
            lastLatencyMs = p.getLong("latency", -1).takeIf { it >= 0 },
        )
    }
    private fun save(context: Context, value: Snapshot) {
        mutable.value = value
        prefs(context).edit {
            putInt("battery", value.batteryPct ?: -1)
            putBoolean("charging", value.charging)
            putLong("sample", value.sampleAt)
            putInt("baseline", value.baselinePct ?: -1)
            putLong("baseline_at", value.baselineAt)
            putInt("ok", value.ok)
            putInt("fail", value.fail)
            putLong("last_success", value.lastSuccessAt)
            putLong("latency", value.lastLatencyMs ?: -1)
        }
    }
    @Synchronized fun sample(context: Context) {
        val manager = context.getSystemService(BatteryManager::class.java) ?: return
        val level = manager.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY).takeIf { it in 0..100 }
        save(context, mutable.value.withBattery(level, manager.isCharging, System.currentTimeMillis()))
    }
    @Synchronized fun result(context: Context, success: Boolean, latencyMs: Long) =
        save(context, mutable.value.result(success, latencyMs, System.currentTimeMillis()))

    /** Optional, authenticated telemetry sent only to the already-paired home. Counts describe completed check cycles. */
    fun addMetrics(context: Context, url: HttpUrl): HttpUrl {
        if (!sharing(context)) return url
        val s = mutable.value
        return url.newBuilder().apply {
            s.batteryPct?.let { addQueryParameter("battery_pct", it.toString()) }
            if (s.batteryPct != null) addQueryParameter("charging", if (s.charging) "1" else "0")
            addQueryParameter("poll_ok", s.ok.toString())
            addQueryParameter("poll_fail", s.fail.toString())
            s.lastLatencyMs?.let { addQueryParameter("last_latency_ms", it.toString()) }
        }.build()
    }

    @Synchronized fun reset(context: Context) {
        // On re-pair, do not send historical metrics from the previous home.
        val sharing = sharing(context)
        prefs(context).edit { clear(); putBoolean("sharing", sharing) }
        mutable.value = Snapshot()
    }
}
