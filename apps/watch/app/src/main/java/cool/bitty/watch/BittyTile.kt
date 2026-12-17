package cool.bitty.watch

import androidx.compose.ui.graphics.toArgb
import androidx.concurrent.futures.SuspendToFutureAdapter
import androidx.wear.protolayout.ActionBuilders
import androidx.wear.protolayout.ColorBuilders.argb
import androidx.wear.protolayout.DimensionBuilders.dp
import androidx.wear.protolayout.DimensionBuilders.expand
import androidx.wear.protolayout.LayoutElementBuilders
import androidx.wear.protolayout.ModifiersBuilders
import androidx.wear.protolayout.ProtoLayoutScope
import androidx.wear.protolayout.ResourceBuilders
import androidx.wear.protolayout.TimelineBuilders
import androidx.wear.tiles.RequestBuilders
import androidx.wear.tiles.TileBuilders
import androidx.wear.tiles.TileService
import android.content.Context
import com.google.common.util.concurrent.ListenableFuture
import cool.bitty.watch.face.FacePicture
import kotlinx.coroutines.Dispatchers

/** A tile with Bitty's face: tap it and she listens, unless she's paused. */
class BittyTile : TileService() {
    private val image by lazy {
        val picture = FacePicture.of(assets)
        ResourceBuilders.ImageResource.Builder()
            .setInlineResource(
                ResourceBuilders.InlineImageResource.Builder()
                    .setData(FacePicture.png(picture))
                    .setWidthPx(picture.width)
                    .setHeightPx(picture.height)
                    .setFormat(ResourceBuilders.IMAGE_FORMAT_UNDEFINED)
                    .build(),
            )
            .build()
    }

    override fun onTileRequest(requestParams: RequestBuilders.TileRequest): ListenableFuture<TileBuilders.Tile> =
        SuspendToFutureAdapter.launchFuture(Dispatchers.IO) {
            TileBuilders.Tile.Builder()
                .setResourcesVersion(RESOURCES)
                .setTileTimeline(TimelineBuilders.Timeline.fromLayoutElement(layout(requestParams.scope)))
                .build()
        }

    // Tile hosts that ask for resources separately (the watch's, today) get
    // the same picture here.
    override fun onTileResourcesRequest(
        requestParams: RequestBuilders.ResourcesRequest,
    ): ListenableFuture<ResourceBuilders.Resources> = SuspendToFutureAdapter.launchFuture(Dispatchers.IO) {
        ResourceBuilders.Resources.Builder().setVersion(RESOURCES).addIdToImageMapping(FACE, image).build()
    }

    private fun layout(scope: ProtoLayoutScope): LayoutElementBuilders.LayoutElement {
        val talk = ModifiersBuilders.Clickable.Builder()
            .setId("talk")
            .setOnClick(
                ActionBuilders.LaunchAction.Builder()
                    .setAndroidActivity(
                        ActionBuilders.AndroidActivity.Builder()
                            .setPackageName(packageName)
                            .setClassName(BittyActivity::class.java.name)
                            .build(),
                    )
                    .build(),
            )
            .build()
        val face = LayoutElementBuilders.Image.Builder(scope)
            .setImageResource(image, FACE)
            .setWidth(dp(FACE_DP))
            .setHeight(dp(FACE_DP))
            .setModifiers(ModifiersBuilders.Modifiers.Builder().setClickable(talk).build())
            .build()
        val hint = LayoutElementBuilders.Text.Builder()
            .setText(if (Bitty.Kept.paused(this)) "Paused" else "Tap to talk")
            .setFontStyle(LayoutElementBuilders.FontStyle.Builder().setColor(argb(Faint.toArgb())).build())
            .build()
        return LayoutElementBuilders.Box.Builder()
            .setWidth(expand())
            .setHeight(expand())
            .addContent(
                LayoutElementBuilders.Column.Builder()
                    .addContent(face)
                    .addContent(LayoutElementBuilders.Spacer.Builder().setHeight(dp(8f)).build())
                    .addContent(hint)
                    .build(),
            )
            .build()
    }

    companion object {
        /** Asks the watch to draw the tile again (she was paused or came back). */
        fun update(context: Context) = getUpdater(context).requestUpdate(BittyTile::class.java)

        private const val RESOURCES = "3"
        private const val FACE = "face"
        private const val FACE_DP = 130f
    }
}
