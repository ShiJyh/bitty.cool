package cool.bitty.watch.face

import android.content.res.AssetManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.unit.IntOffset
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/** Bitty's moods, as `packages/face` exports them. The first five end a reply;
 * the rest show what Bitty is doing. */
enum class Mood(val key: String) {
    Idle("idle"),
    Happy("happy"),
    Sleepy("sleepy"),
    Surprised("surprised"),
    Love("love"),
    Listening("listening"),
    Thinking("thinking"),
    Speaking("speaking"),
    Asking("asking"),
    Offline("offline"),
}

/** `face.json`: where each mood's frames are in its sheet and how long they
 * last. The clock is left for later. */
@Serializable
data class Manifest(
    val size: Int,
    val round: Boolean = false,
    val columns: Int,
    val frameMs: Int,
    val moods: Map<String, Loop>,
    val clock: Clock? = null,
) {
    @Serializable
    data class Loop(val sheet: String, val frames: Int)

    /** The clock, in parts: faces with their eyes left out while the time
     * shows, and the light of each digit in each place (see packages/face). */
    @Serializable
    data class Clock(
        val sheet: String,
        val frames: Int,
        val eyesShut: Int,
        val digitsOpen: Int,
        val night: Night,
        val faces: Map<String, ClockFace>,
        val digits: Int,
        val colon: Int,
    )

    @Serializable
    data class Night(val from: Int, val until: Int, val brightness: Double)

    @Serializable
    data class ClockFace(val start: Int)

    fun loop(mood: Mood): Loop =
        moods[mood.key] ?: error("face.json has no ${mood.key}; export the face again")

    /** How long one loop of a mood lasts. */
    fun loopMs(mood: Mood): Long = loop(mood).frames.toLong() * frameMs

    /** The frame of a mood `ms` into its loop. */
    fun frame(mood: Mood, ms: Long): Int = ((ms / frameMs) % loop(mood).frames).toInt()

    /** The top left corner of a frame's tile in its sheet. */
    fun tile(frame: Int): IntOffset = IntOffset((frame % columns) * size, (frame / columns) * size)

    companion object {
        private val json = Json { ignoreUnknownKeys = true }

        fun parse(text: String): Manifest = json.decodeFromString(serializer(), text)
    }
}

/**
 * The face exported to `assets/face`. A mood's sheet (a few hundred KB once
 * decoded) is decoded off the main thread before it's first shown
 * ([prepare]), and only the last few are kept: a watch short of memory kills
 * the biggest apps first. Use it from the main thread.
 */
class Face(val manifest: Manifest, private val assets: AssetManager) {
    private val sheets = object : LinkedHashMap<String, ImageBitmap>(KEPT, 0.75f, true) {
        override fun removeEldestEntry(eldest: Map.Entry<String, ImageBitmap>) = size > KEPT
    }

    /** Decodes a mood's sheet, unless it's kept already. */
    suspend fun prepare(mood: Mood) {
        val name = manifest.loop(mood).sheet
        if (name in sheets) return
        sheets[name] = withContext(Dispatchers.IO) { decode(name).asImageBitmap() }
    }

    /** A mood's sheet: prepared, or decoded here if it wasn't. */
    fun sheet(mood: Mood): ImageBitmap {
        val name = manifest.loop(mood).sheet
        return sheets.getOrPut(name) { decode(name).asImageBitmap() }
    }

    /** The clock's sheet as pixels, for the still clock (see [Clock.still]),
     * and its width; null if the export has no clock. Not kept; any thread. */
    fun clockPixels(): Pair<IntArray, Int>? {
        val name = manifest.clock?.sheet ?: return null
        val bitmap = decode(name)
        val pixels = IntArray(bitmap.width * bitmap.height)
        bitmap.getPixels(pixels, 0, bitmap.width, 0, 0, bitmap.width, bitmap.height)
        bitmap.recycle()
        return pixels to bitmap.width
    }

    private fun decode(name: String): Bitmap = assets.open("$DIR/$name").use { BitmapFactory.decodeStream(it) }

    companion object {
        private const val DIR = "face"

        /** The mood on screen, the next one and the one after it, and idle,
         * which most end on. */
        private const val KEPT = 4

        /** Reads the manifest and decodes idle, the first face shown. */
        fun load(assets: AssetManager): Face {
            val manifest = assets.open("$DIR/face.json").use { Manifest.parse(it.reader().readText()) }
            return Face(manifest, assets).also { it.sheet(Mood.Idle) }
        }
    }
}
