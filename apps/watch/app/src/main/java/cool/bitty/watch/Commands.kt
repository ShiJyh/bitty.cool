package cool.bitty.watch

import android.os.SystemClock
import android.util.Log
import cool.bitty.watch.server.Credentials
import java.io.IOException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.add
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

/** One of the commands Bitty proposed: what it does, what to say for it, the
 * command it runs and whether it's switched on, as Settings shows them. */
data class Proposed(
    val id: String,
    val description: String,
    val saidAs: List<String>,
    val command: String,
    val enabled: Boolean = true,
)

/** What Bitty's server does at once: command ids by the phrase that runs them,
 * Bitty's approved commands and her proposals waiting for the user, and how a home command
 * starts (for Home Assistant's own assistant). */
data class Known(
    val phrases: Map<String, String> = emptyMap(),
    val approved: List<Proposed> = emptyList(),
    val proposals: List<Proposed> = emptyList(),
    val homeStarts: List<String> = emptyList(),
)

/**
 * What Bitty's server does at once, without asking Hermes ("wake the
 * desktop", "is the NAS up", and commands Bitty proposed and the user
 * approved): it says which phrases run which command, and the watch runs one
 * when the user says exactly that. Answers in a second instead of a model's several.
 */
class Commands(private val http: OkHttpClient) {
    private val state = MutableStateFlow(Known())
    val known: StateFlow<Known> = state.asStateFlow()
    private var learned = 0L

    /** The command `words` run, if they are one of its phrases. */
    fun match(words: String): String? = state.value.phrases[said(words)]

    /** Whether `words` start like a home command: worth asking Home
     * Assistant before Hermes. */
    fun mightBeHome(words: String): Boolean = startsLikeHome(words, state.value.homeStarts)

    /** What Home Assistant's own assistant did or answered for `words`;
     * null when it didn't understand them (ask Hermes instead). Not reaching
     * the server is an IOException. */
    suspend fun home(home: Credentials.Home, words: String): String? {
        val request = Request.Builder()
            .url(home.url.resolve("v1/commands/home")!!)
            .header("Authorization", "Bearer ${home.key}")
            .post(buildJsonObject { put("text", forHome(words)) }.toString().toRequestBody(JSON))
            .build()
        return http.newCall(request).await { response ->
            when {
                response.code == 404 -> null
                !response.isSuccessful -> throw IOException("Bitty's server answered ${response.code}")
                else -> Json.parseToJsonElement(response.body.string()).jsonObject["reply"]?.jsonPrimitive?.contentOrNull
            }
        }
    }

    /** Asks the server what it does, at most every [STALE_MS] unless `now`;
     * when it can't be reached, what was known stands. */
    suspend fun learn(home: Credentials.Home, now: Boolean = false) {
        if (!now && learned != 0L && SystemClock.elapsedRealtime() - learned < STALE_MS) return
        val request = Request.Builder()
            .url(home.url.resolve("v1/commands")!!)
            .header("Authorization", "Bearer ${home.key}")
            .build()
        try {
            state.value = http.newCall(request).await { response ->
                if (!response.isSuccessful) throw IOException("Bitty's server answered ${response.code}")
                parse(response.body.string())
            }
            learned = SystemClock.elapsedRealtime()
        } catch (e: IOException) {
            Log.w(TAG, "couldn't learn the commands", e)
        }
    }

    /** Runs command `id` and gives what Bitty says of it; null when the
     * server no longer has it (ask Hermes instead). Not reaching it is an IOException. */
    suspend fun run(home: Credentials.Home, id: String): String? =
        post(home, "run", buildJsonObject { put("id", id) }) {
            Json.parseToJsonElement(it).jsonObject["reply"]?.jsonPrimitive?.contentOrNull
        }

    /** The user's yes to one of Bitty's proposals; then what the server does is asked again. */
    suspend fun approve(home: Credentials.Home, id: String) = change(home, "approve", buildJsonObject { put("id", id) })

    /** The user's no to one of Bitty's proposals, or one they approved dropped. */
    suspend fun remove(home: Credentials.Home, id: String) = change(home, "remove", buildJsonObject { put("id", id) })

    /** Switches one of Bitty's commands on or off. */
    suspend fun enable(home: Credentials.Home, id: String, on: Boolean) =
        change(home, "enable", buildJsonObject { put("id", id); put("enabled", on) })

    /** New phrases for one of Bitty's commands. Refused (a phrase taken, say)
     * is an IOException with the server's reason. */
    suspend fun rephrase(home: Credentials.Home, id: String, phrases: List<String>) =
        change(home, "update", buildJsonObject { put("id", id); putJsonArray("phrases") { phrases.forEach { add(it) } } })

    private suspend fun change(home: Credentials.Home, route: String, body: JsonObject) {
        post(home, route, body) {}
        learn(home, now = true)
    }

    /** Posts `body` to commands/`route`; null when the server has no such command. */
    private suspend fun <T> post(home: Credentials.Home, route: String, body: JsonObject, read: (String) -> T): T? {
        val request = Request.Builder()
            .url(home.url.resolve("v1/commands/$route")!!)
            .header("Authorization", "Bearer ${home.key}")
            .post(body.toString().toRequestBody(JSON))
            .build()
        return http.newCall(request).await { response ->
            when {
                response.code == 404 -> null
                !response.isSuccessful ->
                    throw IOException(response.body.string().take(200).ifBlank { "Bitty's server answered ${response.code}" })
                else -> read(response.body.string())
            }
        }
    }

    companion object {
        private const val TAG = "BittyCommands"
        private const val STALE_MS = 60 * 60 * 1000L
        private val JSON = "application/json".toMediaType()

        /** `{"commands": [{"id", "phrases", …}], "proposals": […]}`; Bitty's
         * own commands carry what Settings shows of them. */
        internal fun parse(body: String): Known {
            val listed = Json.parseToJsonElement(body).jsonObject
            fun entries(name: String) = listed[name]?.jsonArray.orEmpty().map { it.jsonObject }
            fun text(entry: JsonObject, name: String) = entry[name]!!.jsonPrimitive.content
            fun shown(entry: JsonObject) = Proposed(
                id = text(entry, "id"),
                description = text(entry, "description"),
                saidAs = entry["said_as"]!!.jsonArray.map { it.jsonPrimitive.content },
                command = text(entry, "command"),
                enabled = entry["enabled"]?.jsonPrimitive?.booleanOrNull ?: true,
            )
            val commands = entries("commands")
            return Known(
                phrases = commands.flatMap { entry ->
                    entry["phrases"]!!.jsonArray.map { it.jsonPrimitive.content to text(entry, "id") }
                }.toMap(),
                approved = (commands.filter { "command" in it } + entries("disabled")).map(::shown).sortedBy { it.description },
                proposals = entries("proposals").map(::shown),
                homeStarts = listed["home"]?.jsonArray.orEmpty().map { it.jsonPrimitive.content },
            )
        }

        /** What Home Assistant is told: the words without "Bitty" before them
         * or "please", as [said] drops them for matching. */
        internal fun forHome(words: String): String =
            words.trim()
                .replace(Regex("""^(?:(?:hey|ok|okay)\s+)?bitty\b[\s,.!]*""", RegexOption.IGNORE_CASE), "")
                .replace(Regex("""^please\b[\s,]*""", RegexOption.IGNORE_CASE), "")
                .replace(Regex("""[\s,]*\bplease[.!?]*$""", RegexOption.IGNORE_CASE), "")
                .trim()

        /** Whether `words` start with one of `starts` (as [said] writes them). */
        internal fun startsLikeHome(words: String, starts: List<String>): Boolean =
            said(words).let { said -> starts.any(said::startsWith) }

        /** A command's phrases as Phrases shows them for editing, commas between;
         * a comma inside one becomes a space (punctuation never counts, see
         * [said]), so the phrases come back as they were. */
        fun typed(phrases: List<String>): String =
            phrases.joinToString(", ") { it.replace(Regex("""\s*,\s*"""), " ").trim() }

        /** What was typed in Phrases, as phrases. */
        fun phrases(typed: String): List<String> = typed.split(",").map { it.trim() }.filter { it.isNotEmpty() }

        /** A phrase as compared, exactly as the server compares them (`said` in
         * apps/server commands.py): lower case, letters and digits only, no
         * spaces; without "Bitty" before it or "please". */
        internal fun said(words: String): String =
            listOf("heybitty", "okbitty", "bitty", "please")
                .fold(words.lowercase().replace(Regex("""[^\p{L}\p{N}]+"""), "")) { said, before -> said.removePrefix(before) }
                .removeSuffix("please")
    }
}
