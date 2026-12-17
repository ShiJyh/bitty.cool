package cool.bitty.watch

import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json

/** One message of the chat: the user's or Bitty's. */
@Serializable
data class Line(val mine: Boolean, val text: String)

/** The chat, kept on the watch between runs, its last [KEPT] lines. */
class ChatLog(private val file: File) {
    fun load(): List<Line> =
        runCatching { json.decodeFromString(serializer, file.readText()) }.getOrDefault(emptyList())

    /** Replaces the saved chat in one step, so a reader never sees half of it.
     * Call it from one writer at a time. */
    fun save(lines: List<Line>) {
        val tmp = File(file.parentFile, "${file.name}.tmp")
        tmp.writeText(json.encodeToString(serializer, lines.takeLast(KEPT)))
        Files.move(tmp.toPath(), file.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
    }

    companion object {
        const val KEPT = 100
        private val json = Json { ignoreUnknownKeys = true }
        private val serializer = ListSerializer(Line.serializer())
    }
}
