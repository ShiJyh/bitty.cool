package cool.bitty.watch.face

import java.time.LocalTime

/**
 * The face she rests in when nothing's going on: idle by day, sleepy at
 * night (the hours her clock is sleepy, from packages/face) and when the
 * watch's battery is low, so a glance says so.
 */
fun resting(night: Manifest.Night?, time: LocalTime, batteryLow: Boolean): Mood {
    val asleep = night != null && (time.hour >= night.from || time.hour < night.until)
    return if (asleep || batteryLow) Mood.Sleepy else Mood.Idle
}

/** At or below this, off the charger, the battery is low. */
const val LOW_BATTERY = 15
