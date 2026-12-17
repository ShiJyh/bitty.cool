package cool.bitty.watch.hermes

import cool.bitty.watch.await
import java.io.IOException
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.buffer
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.HttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.sse.EventSource
import okhttp3.sse.EventSourceListener
import okhttp3.sse.EventSources

/** What a run tells the watch while Hermes works on it. */
sealed interface RunEvent {
    data class Delta(val text: String) : RunEvent

    /** A message Hermes finished before using a tool ("Let me check."): the
     * deltas so far were it, and the answer comes after. */
    data object Interim : RunEvent

    /**
     * Hermes wants a yes or no before it goes on: what it wants to do, the
     * command (with any secrets already blanked by Hermes), the answers it
     * takes and, if it says, how long it waits before denying. A gateway with
     * session authority names the request `prompt_id` and adds the
     * run's `execution_generation`, which the answer must carry back.
     */
    data class Approval(
        val requestId: String?,
        val generation: Int?,
        val description: String,
        val command: String,
        val choices: List<String>,
        val timeoutSeconds: Int?,
    ) : RunEvent

    /** Approval `requestId` was answered, somewhere, and the run goes on;
     * null when the event names none (Hermes may not). */
    data class Answered(val requestId: String?) : RunEvent {
        /** Whether it closes the approval shown, `shown` its request id: only
         * the one it names, so the settling of an older one never dismisses
         * a newer; one that names none closes whichever is shown. */
        fun closes(shown: String?): Boolean = requestId == null || requestId == shown
    }

    data class Completed(val output: String) : RunEvent

    /** The run failed, was cancelled or was interrupted. */
    data class Failed(val error: String) : RunEvent

    companion object {
        /** An event from a run's stream, or null for one the watch doesn't use. */
        fun parse(data: String): RunEvent? {
            val event = Json.parseToJsonElement(data).jsonObject
            fun field(name: String) = event[name]?.jsonPrimitive?.contentOrNull
            return when (val name = field("event")) {
                "message.delta" -> field("delta")?.let(::Delta)
                "message.interim" -> Interim
                "approval.request" -> Approval(
                    requestId = field("request_id") ?: field("prompt_id"),
                    generation = field("execution_generation")?.toIntOrNull(),
                    description = field("description").orEmpty(),
                    command = field("command").orEmpty(),
                    choices = event["choices"]?.jsonArray?.mapNotNull { it.jsonPrimitive.contentOrNull }.orEmpty(),
                    timeoutSeconds = field("timeout_s")?.toDoubleOrNull()?.toInt(),
                )
                "approval.responded", "approval.settled" -> Answered(field("request_id") ?: field("prompt_id"))
                "run.completed" -> Completed(field("output").orEmpty())
                "run.failed", "run.cancelled", "run.interrupted" ->
                    Failed(field("error") ?: name.removePrefix("run."))
                else -> null
            }
        }
    }
}

/** Hermes said no: the key was refused, or the request was. */
class HermesRefused(val status: Int, message: String) : IOException(message)

/**
 * Hermes's API server, through Bitty's server (which holds Hermes's own key),
 * default profile: a run per thing said, in the conversation Hermes keeps
 * under `session` (see [Conversation]).
 */
class Hermes(
    private val http: OkHttpClient,
    private val base: HttpUrl,
    private val key: String,
    private val session: String,
    /** the first wait before a dropped stream is tried again, doubling */
    private val retryMs: Long = 1_000L,
    /** how long, in waits between tries, a dropped run is tried for */
    private val recoverMs: Long = 60_000L,
) {
    /** Starts a run and gives its id; `instructions` are for this run only
     * (an overheard follow-up, say). The answer is read off the caller's
     * thread; one that isn't a run is an IOException, like no answer. */
    suspend fun start(input: String, instructions: String? = null): String {
        val body = buildJsonObject {
            put("input", input)
            instructions?.let { put("instructions", it) }
        }.toString()
        val request = request("v1/runs")
            .header("X-Hermes-Session-Key", session)
            .post(body.toRequestBody(JSON))
            .build()
        return http.newCall(request).await { response -> runId(checked(response).body.string()) }
    }

    private fun runId(text: String): String =
        runCatching { Json.parseToJsonElement(text).jsonObject["run_id"]?.jsonPrimitive?.contentOrNull }.getOrNull()
            ?: throw IOException("not a run: ${text.take(200)}")

    /** Answers an approval: `choice` is once, session or deny (never always
     * from the watch). With session authority the answer is exactly the
     * request, its generation and the choice. */
    suspend fun approve(runId: String, approval: RunEvent.Approval, choice: String) {
        val body = buildJsonObject {
            approval.requestId?.let { put("request_id", it) }
            approval.generation?.let { put("execution_generation", it) }
            put("choice", choice)
        }.toString()
        val request = request("v1/runs/$runId/approval").post(body.toRequestBody(JSON)).build()
        http.newCall(request).await { checked(it) }
    }

    /**
     * A run's events until it ends. The run goes on at home whatever the
     * watch's network does, so a stream that drops (or never opened) is
     * picked up again where it was (`Last-Event-ID`, the last event's, used
     * or not), or the run's stored outcome is read, for up to [recoverMs] of
     * waiting between tries. Fails with IOException when none of that works,
     * HermesRefused when home turns the watch down.
     */
    fun events(runId: String): Flow<RunEvent> = flow {
        var last: String? = null
        // an event reached the caller: a stream without ids can't be picked up
        // again without saying it twice, so then only the outcome is read
        var shown = false
        var waited = 0L
        var tries = 0
        while (true) {
            val failure = try {
                if (last != null || !shown) {
                    stream(runId, last).collect { (id, event) ->
                        if (id != null) last = id
                        // flowing again: the next drop has the whole wait
                        waited = 0
                        tries = 0
                        if (event == null) return@collect
                        shown = true
                        emit(event)
                        if (event is RunEvent.Completed || event is RunEvent.Failed) throw Ended()
                    }
                }
                IOException("the run's stream ended before the run did")
            } catch (_: Ended) {
                return@flow
            } catch (refused: HermesRefused) {
                // gone from the stream (404) or home's own trouble (5xx) is
                // worth another look; the key or the run refused isn't
                if (refused.status != 404 && refused.status < 500) throw refused
                refused
            } catch (e: IOException) {
                e
            }
            val outcome = try {
                outcome(runId)
            } catch (refused: HermesRefused) {
                if (refused.status != 404 && refused.status < 500) throw refused
                null
            } catch (_: IOException) {
                null
            }
            if (outcome != null) {
                emit(outcome)
                return@flow
            }
            val wait = minOf(retryMs shl minOf(tries++, 4), MAX_WAIT_MS)
            if (waited + wait > recoverMs) throw failure
            waited += wait
            delay(wait)
        }
    }

    private class Ended : RuntimeException()

    /** How a run ended, from Hermes's store of it; null if it hasn't. */
    private suspend fun outcome(runId: String): RunEvent? =
        http.newCall(request("v1/runs/$runId").build()).await { response ->
            val found = Json.parseToJsonElement(checked(response).body.string()).jsonObject
            fun field(name: String) = found[name]?.jsonPrimitive?.contentOrNull
            when (val status = field("status")) {
                "completed" -> RunEvent.Completed(field("output").orEmpty())
                "failed", "cancelled", "interrupted" -> RunEvent.Failed(field("error") ?: status)
                else -> null
            }
        }

    /** One connection to a run's events: each with its id, and the event
     * itself unless it's one the watch doesn't use (its id still counts). */
    private fun stream(runId: String, after: String?): Flow<Pair<String?, RunEvent?>> = callbackFlow {
        val listener = object : EventSourceListener() {
            override fun onEvent(eventSource: EventSource, id: String?, type: String?, data: String) {
                trySend(id to runCatching { RunEvent.parse(data) }.getOrNull())
            }

            override fun onClosed(eventSource: EventSource) {
                channel.close(IOException("the run's stream ended before the run did"))
            }

            override fun onFailure(eventSource: EventSource, t: Throwable?, response: Response?) {
                // a refusal as itself; anything else, such as a page that isn't
                // an event stream, as not reaching home
                val refused = response?.let { runCatching { checked(it) }.exceptionOrNull() }
                channel.close(refused ?: t as? IOException ?: IOException("the run's stream broke", t))
            }
        }
        val events = request("v1/runs/$runId/events").apply { after?.let { header("Last-Event-ID", it) } }.build()
        val source = EventSources.createFactory(http).newEventSource(events, listener)
        awaitClose { source.cancel() }
    }.buffer(Channel.UNLIMITED) // never drop an event, the last least of all

    private fun request(path: String) = Request.Builder()
        .url(base.newBuilder().addPathSegments(path).build())
        .header("Authorization", "Bearer $key")

    private fun checked(response: Response): Response {
        if (response.isSuccessful) return response
        val detail = runCatching { response.peekBody(2048).string() }.getOrDefault("")
        throw HermesRefused(response.code, "Hermes answered ${response.code}: $detail")
    }

    companion object {
        private val JSON = "application/json".toMediaType()
        private const val MAX_WAIT_MS = 10_000L
    }
}
