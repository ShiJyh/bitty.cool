package cool.bitty.watch

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.SystemClock
import android.provider.Settings
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.withTimeoutOrNull

/**
 * Whether the user's arm is down, from the watch's gravity sensor, for a follow-up:
 * one that's said to Bitty comes with the wrist still up, and turning to talk
 * to someone usually drops the arm. The forearm runs along the watch's 9-to-3
 * axis; down is the hand end of it pointing at the ground (the arm hanging at
 * their side), whereas held up to look or to talk into it points level or up.
 * Which end is the hand's comes from the wrist they wear it on (Wear OS's
 * setting). Read only while a follow-up is listened for.
 */
class Wrist(private val context: Context) {
    private val sensors = context.getSystemService(SensorManager::class.java)
    private val gravity = sensors?.getDefaultSensor(Sensor.TYPE_GRAVITY)

    /** Whether the arm is down now, and stays so a moment: a glance isn't a
     * drop, and a first reading up says no at once. Not when the watch can't tell. */
    suspend fun down(): Boolean {
        if (gravity == null) return false
        val lowering = Lowering()
        val decided = withTimeoutOrNull(FIRST_READING_MS + HOLD_MS) {
            handwards().first { !isDown(it) || lowering.add(SystemClock.elapsedRealtime(), it) }
        }
        return decided != null && isDown(decided)
    }

    /** Returns once the arm has been down for a moment; never, when the watch can't tell. */
    suspend fun lowered() {
        if (gravity == null) awaitCancellation()
        val lowering = Lowering()
        handwards().first { lowering.add(SystemClock.elapsedRealtime(), it) }
    }

    /** Gravity along the forearm, towards the hand, m/s²: -9.8 hanging, 0 level, +9.8 hand up.
     * Which end is the hand's is read each time: the user may change wrists. */
    private fun handwards(): Flow<Float> = callbackFlow {
        val handward = handward(Settings.Global.getString(context.contentResolver, WRIST_SETTING))
        val listener = object : SensorEventListener {
            override fun onSensorChanged(event: SensorEvent) {
                trySend(event.values[0] * handward)
            }

            override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit
        }
        sensors!!.registerListener(listener, gravity, SensorManager.SENSOR_DELAY_UI)
        awaitClose { sensors.unregisterListener(listener) }
    }

    /** Down once readings say so for [HOLD_MS] without a break. */
    internal class Lowering {
        private var since: Long? = null

        fun add(at: Long, handwards: Float): Boolean {
            if (!isDown(handwards)) {
                since = null
                return false
            }
            val start = since ?: at.also { since = it }
            return at - start >= HOLD_MS
        }
    }

    internal companion object {
        // Wear OS's: 0 left wrist, 1 left turned round, 2 right wrist, 3 right turned round
        const val WRIST_SETTING = "wear_wrist_orientation_mode"
        // the hand within about 30° of straight down
        const val DOWN_HANDWARDS = -8.5f
        const val HOLD_MS = 600L
        const val FIRST_READING_MS = 400L

        /** Which way along the 9-to-3 axis the hand is: towards 3 worn on the
         * left wrist, towards 9 on the right, the other way turned round. */
        fun handward(mode: String?): Float = if (mode == "1" || mode == "2") -1f else 1f

        fun isDown(handwards: Float) = handwards <= DOWN_HANDWARDS
    }
}
