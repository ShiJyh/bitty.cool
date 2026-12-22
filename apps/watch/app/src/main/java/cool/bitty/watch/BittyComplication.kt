package cool.bitty.watch

import android.app.PendingIntent
import android.content.Intent
import android.graphics.drawable.Icon
import androidx.wear.watchface.complications.data.ComplicationData
import androidx.wear.watchface.complications.data.ComplicationType
import androidx.wear.watchface.complications.data.MonochromaticImage
import androidx.wear.watchface.complications.data.MonochromaticImageComplicationData
import androidx.wear.watchface.complications.data.PlainComplicationText
import androidx.wear.watchface.complications.data.ShortTextComplicationData
import androidx.wear.watchface.complications.data.SmallImage
import androidx.wear.watchface.complications.data.SmallImageComplicationData
import androidx.wear.watchface.complications.data.SmallImageType
import androidx.wear.watchface.complications.datasource.ComplicationRequest
import androidx.wear.watchface.complications.datasource.SuspendingComplicationDataSourceService
import cool.bitty.watch.face.FacePicture

/** Bitty on the watch face: her face, or her icon and name; a tap and she listens. */
class BittyComplication : SuspendingComplicationDataSourceService() {
    // drawn once, not on every update the watch face asks for
    private val face by lazy { FacePicture.of(assets, led = 3) }

    override suspend fun onComplicationRequest(request: ComplicationRequest): ComplicationData? =
        data(request.complicationType, open())

    override fun getPreviewData(type: ComplicationType): ComplicationData? = data(type, null)

    private fun data(type: ComplicationType, tap: PendingIntent?): ComplicationData? {
        val name = PlainComplicationText.Builder(getString(R.string.app_name)).build()
        val icon = MonochromaticImage.Builder(Icon.createWithResource(this, R.drawable.ic_bitty)).build()
        return when (type) {
            ComplicationType.SMALL_IMAGE -> SmallImageComplicationData.Builder(
                SmallImage.Builder(Icon.createWithBitmap(face), SmallImageType.PHOTO).build(),
                name,
            ).setTapAction(tap).build()
            ComplicationType.MONOCHROMATIC_IMAGE ->
                MonochromaticImageComplicationData.Builder(icon, name).setTapAction(tap).build()
            ComplicationType.SHORT_TEXT ->
                ShortTextComplicationData.Builder(name, name).setMonochromaticImage(icon).setTapAction(tap).build()
            else -> null
        }
    }

    private fun open(): PendingIntent = PendingIntent.getActivity(
        this,
        1,
        Intent(this, BittyActivity::class.java).setAction(Intent.ACTION_MAIN),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )
}
