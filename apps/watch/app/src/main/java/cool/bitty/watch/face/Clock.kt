package cool.bitty.watch.face

import java.time.LocalTime

/**
 * Bitty telling the time, still: the clock's face holding the digits, added
 * up from the exported parts as the site's player does
 * (packages/face/player/player.ts, mirroring packages/face's clock.py): the
 * face for the hour, plus the light of each digit in its place and of the
 * colon, times the night's brightness. Pixels are ARGB, `size` × `size`.
 */
object Clock {
    private const val SLOTS = 4

    fun still(manifest: Manifest, sheet: IntArray, sheetWidth: Int, time: LocalTime): IntArray {
        val clock = requireNotNull(manifest.clock) { "this export has no clock" }
        val night = time.hour >= clock.night.from || time.hour < clock.night.until
        val face = clock.faces.getValue(if (night) "sleepy" else if (time.minute == 0) "surprised" else "idle")
        val brightness = if (night) clock.night.brightness else 1.0
        val out = IntArray(manifest.size * manifest.size)
        add(out, manifest, sheet, sheetWidth, face.start + clock.digitsOpen, 1.0)
        val step = clock.digitsOpen - clock.eyesShut
        digits(time).forEachIndexed { slot, digit ->
            add(out, manifest, sheet, sheetWidth, clock.digits + (step * SLOTS + slot) * 10 + digit, brightness)
        }
        add(out, manifest, sheet, sheetWidth, clock.colon + step, brightness)
        return out
    }

    /** 12-hour, as the panel shows it: 10:42, 12:05, 09:30. */
    fun digits(time: LocalTime): List<Int> {
        val hour = (time.hour % 12).let { if (it == 0) 12 else it }
        return listOf(hour / 10, hour % 10, time.minute / 10, time.minute % 10)
    }

    /** Adds a tile's light to `out`: light adds to the face behind it. */
    private fun add(out: IntArray, manifest: Manifest, sheet: IntArray, sheetWidth: Int, tile: Int, brightness: Double) {
        val size = manifest.size
        val left = (tile % manifest.columns) * size
        val top = (tile / manifest.columns) * size
        for (y in 0 until size) {
            for (x in 0 until size) {
                val from = sheet[(top + y) * sheetWidth + left + x]
                val to = out[y * size + x]
                fun channel(shift: Int) =
                    minOf(255, (to shr shift and 0xFF) + Math.round((from shr shift and 0xFF) * brightness).toInt())
                out[y * size + x] = (0xFF shl 24) or (channel(16) shl 16) or (channel(8) shl 8) or channel(0)
            }
        }
    }

    /**
     * The clock for a screen in ambient mode, which should be mostly off: only
     * its pale, bright pixels (eyes, digits, brows), dimmed; not the glass's
     * saturated violet, nor anything outside the round screen.
     */
    fun ambient(pixels: IntArray, size: Int): IntArray {
        val middle = (size - 1) / 2.0
        val inside = size / 2.0
        return IntArray(pixels.size) { i ->
            val p = pixels[i]
            val r = p shr 16 and 0xFF
            val g = p shr 8 and 0xFF
            val b = p and 0xFF
            val dx = i % size - middle
            val dy = i / size - middle
            if (minOf(r, g, b) < PALE || dx * dx + dy * dy > inside * inside) {
                0xFF000000.toInt()
            } else {
                (0xFF shl 24) or (r * DIM / 100 shl 16) or (g * DIM / 100 shl 8) or (b * DIM / 100)
            }
        }
    }

    private const val PALE = 90 // the brows' least channel is 173; the glass's sweep, 58
    private const val DIM = 70 // percent
}
