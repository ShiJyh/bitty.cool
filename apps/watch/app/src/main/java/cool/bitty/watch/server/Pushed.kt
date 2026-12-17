package cool.bitty.watch.server

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull

/** What a push from Bitty's server says, opened: UTF-8 JSON with a message
 * id, when it stops mattering and its kind. Kinds and fields this app
 * doesn't know are ignored, so a newer server can add them. */
sealed interface Pushed {
    /** A message for the user (Hermes's): into the chat, said or shown. */
    data class Message(val title: String, val text: String) : Pushed

    /** A new OpenChamber item, to show now; the list is fetched after. */
    data class Item(val id: Int, val ref: String, val title: String, val text: String) : Pushed

    /** OpenChamber's list changed (items went): fetched again. */
    data object Listed : Pushed

    /** The settings changed on the console: fetched again. */
    data object Settings : Pushed

    companion object {
        /** How many message ids are kept, so one delivered twice shows once.
         * A push delivered again comes within its time to live (a day at
         * most, the server's `MESSAGE_TTL`), after which `exp` drops it
         * anyway; 100 is far more pushes than a day brings, in a list of a
         * few KB in prefs. */
        const val KEPT_IDS = 100

        /** The longest message id taken, in characters: the server's are 16
         * (`secrets.token_hex(8)` in its `push.py`); this leaves room for a
         * longer one (a UUID's 36) while bounding what [KEPT_IDS] ids keep. */
        private const val MAX_ID = 64

        /** `text` opened, with its id; null when it's malformed, past its
         * time (`now`, epoch seconds) or of a kind this app doesn't know. */
        fun parse(text: String, now: Long): Pair<String, Pushed>? {
            val body = runCatching { Json.parseToJsonElement(text) as? JsonObject }.getOrNull() ?: return null
            fun field(name: String) = runCatching { body[name]?.jsonPrimitive }.getOrNull()
            // kept joined by commas (BittyPush): an id with one would never match
            val id = field("msg")?.contentOrNull?.takeIf { it.isNotBlank() && it.length <= MAX_ID && ',' !in it } ?: return null
            val until = field("exp")?.longOrNull ?: return null
            if (until < now) return null
            val pushed = when (field("kind")?.contentOrNull) {
                "message" -> Message(
                    title = field("title")?.contentOrNull?.takeIf { it.isNotBlank() } ?: "Bitty",
                    text = field("text")?.contentOrNull?.takeIf { it.isNotBlank() } ?: return null,
                )
                "chamber" -> {
                    val item = field("id")?.intOrNull
                    val ref = field("ref")?.contentOrNull
                    val title = field("title")?.contentOrNull
                    if (field("cleared")?.booleanOrNull == true || item == null || ref == null || title == null) {
                        Listed
                    } else {
                        Item(item, ref, title, field("text")?.contentOrNull.orEmpty())
                    }
                }
                "settings" -> Settings
                else -> return null
            }
            return id to pushed
        }

        /** The ids kept with `id` added, newest last; null when it was seen. */
        fun remember(kept: List<String>, id: String): List<String>? =
            if (id in kept) null else (kept + id).takeLast(KEPT_IDS)
    }
}
