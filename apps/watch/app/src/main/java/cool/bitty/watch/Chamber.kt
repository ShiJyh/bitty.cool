package cool.bitty.watch

import cool.bitty.watch.server.Credentials
import java.io.IOException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

/** One way to answer a field: what's sent, and what's shown. */
data class ChamberOption(val value: String, val label: String, val description: String = "")

/**
 * One thing to answer. `type` is "choice" (one option), "multi" (several),
 * "text" or "number"; `custom` lets a choice be typed instead.
 */
data class ChamberField(
    val key: String,
    val label: String,
    val type: String,
    val options: List<ChamberOption> = emptyList(),
    val custom: Boolean = false,
    val required: Boolean = false,
    val placeholder: String = "",
)

/** A button: its id is what's sent back ("send", "once", "button:0", …). */
data class ChamberAction(val id: String, val label: String) {
    /** Turns something down: drawn in the error colours. */
    val refuses get() = id in setOf("reject", "decline")

    /** Decides nothing (Dismiss, On the computer): drawn outlined. */
    val neutral get() = id in setOf("dismiss", "laptop")
}

/**
 * Something a coding agent waits on the user for: OpenChamber's on the
 * laptop, or Claude Code's or Codex's on one of their computers. A question,
 * a tool's approval ("permission"), a choice page ("page"), a workflow to
 * run, a command to run with their secrets ("secret": the ones not saved are
 * typed here, masked), a session waiting on the laptop itself ("waiting"), or
 * one that finished or failed while the user was away. Numbered by Bitty's
 * server, across them all.
 */
data class ChamberItem(
    val id: Int,
    /** The item itself: an answer carries it, so a card never answers a newer
     * item that got the same number. */
    val ref: String,
    val kind: String,
    /** Who asks: "OpenChamber", "Claude Code" or "Codex", and on which computer
     * (empty for OpenChamber's). */
    val harness: String = "",
    val computer: String = "",
    val project: String,
    val session: String,
    val title: String,
    val text: String,
    val fields: List<ChamberField>,
    val actions: List<ChamberAction>,
) {
    /** What the card is headed with: a lone question rather than OpenCode's
     * generic "Questions" above it. */
    val heading: String
        get() = if (kind == "question" && fields.size == 1) fields[0].label else title

    /** Who asks, where: "Claude Code on Studio". */
    val origin: String
        get() = listOf(harness, computer).filter { it.isNotBlank() }.joinToString(" on ")

    /** A lone choice with nothing else to fill in: a tap on an option answers. */
    val oneTap: Boolean
        get() = fields.size == 1 && fields[0].type == "choice" &&
            actions.filterNot { it.refuses || it.neutral }.map { it.id } == listOf("send")
}

/** What the agents wait on; `reachable` is false while OpenChamber's laptop
 * is away (null without OpenChamber), and `fetched` false until the server has
 * answered once since Bitty started. */
data class Waiting(
    val items: List<ChamberItem> = emptyList(),
    val reachable: Boolean? = null,
    val fetched: Boolean = false,
)

/**
 * What the agents wait on, through Bitty's server, which reads OpenChamber on
 * the laptop and hears from Claude Code and Codex on the computers, and takes
 * the answer back: the list (refreshed when a push says it changed, and when
 * it's opened) and the user's answers.
 */
class Chamber(private val http: OkHttpClient) {
    private val state = MutableStateFlow(Waiting())
    val waiting: StateFlow<Waiting> = state.asStateFlow()

    /** Asks the server what's waiting; not reaching it is an IOException, and what
     * was known stands. */
    suspend fun refresh(home: Credentials.Home) {
        val request = Request.Builder()
            .url(home.url.resolve("v1/chamber")!!)
            .header("Authorization", "Bearer ${home.key}")
            .build()
        state.value = http.newCall(request).await { response ->
            if (!response.isSuccessful) throw IOException("Bitty's server answered ${response.code}")
            parse(response.body.string())
        }
    }

    /** Answers `item` with `action` and the fields' `values`; gives what
     * was done ("allowed", "sent", …). Already answered elsewhere is [Gone];
     * a refusal (a required field left empty) an IOException with the server's reason. */
    suspend fun answer(home: Credentials.Home, item: ChamberItem, action: String, values: Map<String, JsonElement>): String {
        val body = buildJsonObject {
            put("id", item.id)
            put("ref", item.ref)
            put("action", action)
            put("values", JsonObject(values))
        }
        val request = Request.Builder()
            .url(home.url.resolve("v1/chamber/answer")!!)
            .header("Authorization", "Bearer ${home.key}")
            .post(body.toString().toRequestBody(JSON))
            .build()
        val done = http.newCall(request).await { response ->
            when {
                response.code == 410 -> throw Gone()
                !response.isSuccessful ->
                    throw IOException(response.body.string().take(200).ifBlank { "Bitty's server answered ${response.code}" })
                else -> Json.parseToJsonElement(response.body.string()).jsonObject["done"]?.jsonPrimitive?.contentOrNull ?: "answered"
            }
        }
        state.value = state.value.copy(items = state.value.items.filterNot { it.ref == item.ref })
        return done
    }

    /** The item was answered elsewhere, or isn't waiting any more. */
    class Gone : IOException("that isn't waiting any more")

    companion object {
        private val JSON = "application/json".toMediaType()

        /** `{"items": [...], "reachable": true}`, as the server's board.py lists them. */
        internal fun parse(body: String): Waiting {
            val listed = Json.parseToJsonElement(body).jsonObject
            fun JsonObject.text(name: String) = this[name]?.jsonPrimitive?.contentOrNull.orEmpty()
            val items = listed["items"]?.jsonArray.orEmpty().map { it.jsonObject }.map { item ->
                val session = item["session"]?.takeIf { it is JsonObject }?.jsonObject
                ChamberItem(
                    id = item["id"]!!.jsonPrimitive.int,
                    ref = item.text("ref"),
                    kind = item.text("kind"),
                    harness = item.text("harness"),
                    computer = item.text("computer"),
                    project = session?.text("project").orEmpty(),
                    session = session?.text("title").orEmpty(),
                    title = item.text("title"),
                    text = item.text("text"),
                    fields = item["fields"]?.jsonArray.orEmpty().map { it.jsonObject }.map { field ->
                        ChamberField(
                            key = field.text("key"),
                            label = field.text("label"),
                            type = field.text("type"),
                            options = field["options"]?.jsonArray.orEmpty().map { it.jsonObject }.map {
                                ChamberOption(it.text("value"), it.text("label"), it.text("description"))
                            },
                            custom = field["custom"]?.jsonPrimitive?.booleanOrNull ?: false,
                            required = field["required"]?.jsonPrimitive?.booleanOrNull ?: false,
                            placeholder = field.text("placeholder"),
                        )
                    },
                    actions = item["actions"]?.jsonArray.orEmpty().map { it.jsonObject }.map {
                        ChamberAction(it.text("id"), it.text("label"))
                    },
                )
            }
            return Waiting(items, listed["reachable"]?.jsonPrimitive?.booleanOrNull, fetched = true)
        }
    }
}
