package cool.bitty.watch.face

import android.content.res.AssetManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Path
import androidx.core.graphics.createBitmap
import androidx.core.graphics.get
import java.io.ByteArrayOutputStream

/**
 * Bitty's face as a still picture, for the tile and the complication: a frame
 * of a mood from the export, each pixel an LED as on screen, round, with
 * nothing outside the circle.
 */
object FacePicture {
    fun of(assets: AssetManager, mood: Mood = Mood.Idle, frame: Int = 0, led: Int = 6): Bitmap {
        val manifest = assets.open("face/face.json").use { Manifest.parse(it.reader().readText()) }
        val sheet = assets.open("face/${manifest.loop(mood).sheet}").use { BitmapFactory.decodeStream(it) }
        val cells = manifest.size
        val corner = manifest.tile(frame)
        val side = cells * led
        val picture = createBitmap(side, side)
        val canvas = Canvas(picture)
        canvas.clipPath(Path().apply { addCircle(side / 2f, side / 2f, side / 2f, Path.Direction.CW) })
        canvas.drawColor(android.graphics.Color.BLACK)
        val paint = Paint(Paint.ANTI_ALIAS_FLAG)
        val gap = led * 0.14f
        for (y in 0 until cells) {
            for (x in 0 until cells) {
                paint.color = sheet[corner.x + x, corner.y + y]
                canvas.drawRoundRect(
                    x * led + gap / 2, y * led + gap / 2,
                    (x + 1) * led - gap / 2, (y + 1) * led - gap / 2,
                    gap, gap, paint,
                )
            }
        }
        sheet.recycle()
        return picture
    }

    fun png(picture: Bitmap): ByteArray =
        ByteArrayOutputStream().also { picture.compress(Bitmap.CompressFormat.PNG, 100, it) }.toByteArray()
}
