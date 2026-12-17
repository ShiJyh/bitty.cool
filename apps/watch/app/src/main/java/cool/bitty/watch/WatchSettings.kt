package cool.bitty.watch

import cool.bitty.watch.server.Credentials
import java.io.IOException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.addJsonObject
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

/** The watch's settings as they're shared with Bitty's console. `hearing` and
 * `speaking` are where Bitty hears and speaks: [WORKER] (the worker) or
 * [WATCH] (the watch's own); `voice` is the watch's voice, `workerVoice` the
 * speech server's. */
data class Shared(
    val speak: Boolean,
    val followUps: Boolean,
    val voice: String?,
    val ambient: Boolean,
    val hearing: String = WORKER,
    val speaking: String = WORKER,
    val workerVoice: String? = null,
    val wake: Boolean = false,
    val wakeWords: List<String> = DEFAULT_NAMES,
    /** a language the user speaks to her besides English ([Languages]), or none */
    val secondLanguage: String? = null,
    /** the watch's voice for it, and the worker's, if one was picked */
    val voiceSecond: String? = null,
    val workerVoiceSecond: String? = null,
    /** she answers only the user's own voice, when called by name or overhearing */
    val onlyMe: Boolean = false,
    /** the pages between her face and settings, in order ([Pages]); the rest are off */
    val pages: List<String> = Pages.DEFAULT,
    /** paused for privacy: no microphone and no voice, the rest kept as it is */
    val paused: Boolean = false,
)

const val WORKER = "worker"
const val WATCH = "watch"

/** The settings on the server and when they last changed (null: never, from
 * either side); `knows`, the settings it has: one older than the watch knows
 * fewer, and refuses any it doesn't. */
data class Remote(val settings: Shared, val changedAt: String?, val knows: Set<String> = emptySet())

/**
 * The watch's settings, kept on Bitty's server as well, so they can be
 * changed from the console. The watch sends only the settings changed on it
 * (so it never undoes the console's change of another), and keeps each until
 * that very value is home, where it wins: a change made on the watch while
 * home was out of reach overrides one made on the console meanwhile. The server nudges the watch with a push
 * when they change there; the watch also asks each time Bitty opens.
 */
class WatchSettings(private val http: OkHttpClient) {
    suspend fun fetch(home: Credentials.Home): Remote {
        val request = Request.Builder()
            .url(home.url.resolve("v1/watch/settings")!!)
            .header("Authorization", "Bearer ${home.key}")
            .build()
        return http.newCall(request).await { response ->
            if (!response.isSuccessful) throw IOException("Bitty's server answered ${response.code}")
            parse(response.body.string())
        }
    }

    /** Sends the watch's own changes (by the server's names), and on its
     * first sync all its settings, `unset`, which the server keeps for those never
     * set from either side; gives all the settings as they are now on the server. */
    suspend fun send(home: Credentials.Home, changes: JsonObject, unset: Shared? = null, knows: Set<String>? = null): Remote =
        put(home, "v1/watch/settings", body(changes, unset, knows).toString(), ::parse)

    /** The watch's voices the console may pick from: (name, label, language). */
    suspend fun offerVoices(home: Credentials.Home, voices: List<Triple<String, String, String>>) {
        val body = buildJsonObject {
            putJsonArray("voices") {
                for ((name, label, language) in voices) {
                    addJsonObject { put("name", name); put("label", label); put("language", language) }
                }
            }
        }.toString()
        put(home, "v1/watch/voices", body) {}
    }

    private suspend fun <T> put(home: Credentials.Home, path: String, body: String, read: (String) -> T): T {
        val request = Request.Builder()
            .url(home.url.resolve(path)!!)
            .header("Authorization", "Bearer ${home.key}")
            .put(body.toRequestBody(JSON))
            .build()
        return http.newCall(request).await { response ->
            if (!response.isSuccessful) throw IOException("Bitty's server answered ${response.code}")
            read(response.body.string())
        }
    }

    companion object {
        private val JSON = "application/json".toMediaType()

        internal fun parse(body: String): Remote {
            val answer = Json.parseToJsonElement(body).jsonObject
            val watch = answer["watch"]!!.jsonObject
            fun flag(name: String) = watch[name]!!.jsonPrimitive.boolean
            return Remote(
                Shared(
                    speak = flag("speak"),
                    followUps = flag("follow_ups"),
                    voice = watch["voice"]?.jsonPrimitive?.contentOrNull,
                    ambient = flag("ambient"),
                    hearing = watch["hearing"]?.jsonPrimitive?.contentOrNull ?: WORKER,
                    speaking = watch["speaking"]?.jsonPrimitive?.contentOrNull ?: WORKER,
                    workerVoice = watch["worker_voice"]?.jsonPrimitive?.contentOrNull,
                    wake = watch["wake"]?.jsonPrimitive?.boolean ?: false,
                    wakeWords = watch["wake_words"]?.jsonArray?.map { it.jsonPrimitive.content } ?: DEFAULT_NAMES,
                    secondLanguage = watch["second_language"]?.jsonPrimitive?.contentOrNull,
                    voiceSecond = watch["voice_second"]?.jsonPrimitive?.contentOrNull,
                    workerVoiceSecond = watch["worker_voice_second"]?.jsonPrimitive?.contentOrNull,
                    onlyMe = watch["only_me"]?.jsonPrimitive?.boolean ?: false,
                    pages = watch["pages"]?.jsonArray?.map { it.jsonPrimitive.content }?.let(Pages::current) ?: Pages.DEFAULT,
                    paused = watch["paused"]?.jsonPrimitive?.boolean ?: false,
                ),
                answer["changed_at"]?.jsonPrimitive?.contentOrNull,
                watch.keys,
            )
        }

        /** One setting as the server names it. */
        fun change(name: String, value: Boolean): Pair<String, JsonElement> = name to JsonPrimitive(value)
        fun change(name: String, value: String?): Pair<String, JsonElement> = name to (value?.let(::JsonPrimitive) ?: JsonNull)
        fun change(name: String, value: List<String>): Pair<String, JsonElement> = name to JsonArray(value.map(::JsonPrimitive))

        /** Her names as kept in prefs (a JSON list), and back. */
        fun names(kept: String): List<String> = Json.parseToJsonElement(kept).jsonArray.map { it.jsonPrimitive.content }
        fun names(names: List<String>): String = JsonArray(names.map(::JsonPrimitive)).toString()

        /** The changes still to send once `sent` is home: any changed again meanwhile. */
        internal fun unsent(pending: JsonObject, sent: JsonObject) = JsonObject(pending.filter { (name, value) -> sent[name] != value })

        /** The server's settings, but the watch's own for those it hasn't sent yet. */
        internal fun merged(theirs: Shared, mine: Shared, unsent: Set<String>) = Shared(
            speak = if ("speak" in unsent) mine.speak else theirs.speak,
            followUps = if ("follow_ups" in unsent) mine.followUps else theirs.followUps,
            voice = if ("voice" in unsent) mine.voice else theirs.voice,
            ambient = if ("ambient" in unsent) mine.ambient else theirs.ambient,
            hearing = if ("hearing" in unsent) mine.hearing else theirs.hearing,
            speaking = if ("speaking" in unsent) mine.speaking else theirs.speaking,
            workerVoice = if ("worker_voice" in unsent) mine.workerVoice else theirs.workerVoice,
            wake = if ("wake" in unsent) mine.wake else theirs.wake,
            wakeWords = if ("wake_words" in unsent) mine.wakeWords else theirs.wakeWords,
            secondLanguage = if ("second_language" in unsent) mine.secondLanguage else theirs.secondLanguage,
            voiceSecond = if ("voice_second" in unsent) mine.voiceSecond else theirs.voiceSecond,
            workerVoiceSecond = if ("worker_voice_second" in unsent) mine.workerVoiceSecond else theirs.workerVoiceSecond,
            onlyMe = if ("only_me" in unsent) mine.onlyMe else theirs.onlyMe,
            pages = if ("pages" in unsent) mine.pages else theirs.pages,
            paused = if ("paused" in unsent) mine.paused else theirs.paused,
        )

        internal fun body(changes: JsonObject, unset: Shared?, knows: Set<String>? = null) = buildJsonObject {
            put("watch", changes)
            if (unset != null) put("unset", toJson(unset).let { all -> if (knows == null) all else JsonObject(all.filterKeys { it in knows }) })
        }

        internal fun toJson(settings: Shared): JsonObject = buildJsonObject {
            put("speak", settings.speak)
            put("follow_ups", settings.followUps)
            if (settings.voice == null) put("voice", JsonNull) else put("voice", settings.voice)
            put("ambient", settings.ambient)
            put("hearing", settings.hearing)
            put("speaking", settings.speaking)
            if (settings.workerVoice == null) put("worker_voice", JsonNull) else put("worker_voice", settings.workerVoice)
            put("wake", settings.wake)
            putJsonArray("wake_words") { settings.wakeWords.forEach { add(JsonPrimitive(it)) } }
            put("second_language", settings.secondLanguage)
            put("voice_second", settings.voiceSecond)
            put("worker_voice_second", settings.workerVoiceSecond)
            put("only_me", settings.onlyMe)
            putJsonArray("pages") { settings.pages.forEach { add(JsonPrimitive(it)) } }
            put("paused", settings.paused)
        }
    }
}
