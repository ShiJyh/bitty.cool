package cool.bitty.watch.server

import cool.bitty.watch.await
import java.io.IOException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.OkHttpClient
import okhttp3.Request

/** What's connected to the Bitty server this watch is paired with: the
 * watch offers only what's there. `known` is false until the server has said
 * (a fresh pairing's first moments), when nothing is ruled out yet. `hermes`
 * is whether an assistant is connected, whichever it is: [assistant] says
 * which ("hermes" or "openclaw"; a server from before OpenClaw doesn't say). */
data class Connected(
    val hermes: Boolean = false,
    val assistant: String? = null,
    /** OpenChamber, or a computer's Claude Code and Codex: the Agents page */
    val agents: Boolean = false,
    val homeAssistant: Boolean = false,
    val worker: Boolean = false,
    val listening: Boolean = false,
    val known: Boolean = false,
    val mandarin: Boolean = false,
) {
    /** The assistant's name, as the user knows it. */
    val assistantName: String get() = if (assistant == "openclaw") "OpenClaw" else "Hermes"

    /** Kept between starts, so a cold start knows before the server answers. */
    fun encode(): String = listOfNotNull(
        "hermes".takeIf { hermes },
        "openclaw".takeIf { assistant == "openclaw" },
        "agents".takeIf { agents },
        "home_assistant".takeIf { homeAssistant },
        "worker".takeIf { worker },
        "listening".takeIf { listening },
        "mandarin".takeIf { mandarin },
    ).joinToString(",")

    companion object {
        fun decode(kept: String?): Connected {
            if (kept == null) return Connected()
            val on = kept.split(",").toSet()
            // "openchamber": kept by a build from before the Agents page
            return Connected(
                hermes = "hermes" in on,
                assistant = if ("openclaw" in on) "openclaw" else if ("hermes" in on) "hermes" else null,
                agents = "agents" in on || "openchamber" in on,
                homeAssistant = "home_assistant" in on,
                worker = "worker" in on,
                listening = "listening" in on,
                known = true,
                mandarin = "mandarin" in on,
            )
        }
    }
}

/** The server's hello: whether it speaks this app's protocol, which watch
 * it knows this one as, what's connected, and the VAPID key it signs its
 * pushes with, to register with ([Push]). */
data class Hello(val speaks: Boolean, val watch: String?, val connected: Connected, val vapid: String?) {
    companion object {
        /** The protocol this app speaks with Bitty's server (its `PROTOCOLS`). */
        const val PROTOCOL = 1

        fun parse(text: String): Hello {
            val hello = Json.parseToJsonElement(text).jsonObject
            fun JsonObject.flag(name: String) = this[name]?.jsonPrimitive?.booleanOrNull == true
            fun JsonObject.text(name: String) = this[name]?.jsonPrimitive?.contentOrNull
            val connected = hello["connected"]?.jsonObject ?: JsonObject(emptyMap())
            val vapid = (hello["push"] as? JsonObject)?.text("vapid")
            return Hello(
                speaks = hello["protocols"]?.jsonArray?.any { it.jsonPrimitive.intOrNull == PROTOCOL } == true,
                watch = hello.text("watch"),
                connected = Connected(
                    hermes = connected.flag("hermes"),
                    assistant = connected.text("assistant") ?: "hermes".takeIf { connected.flag("hermes") },
                    // a server from before Claude Code and Codex says only OpenChamber
                    agents = connected.flag("agents") || connected.flag("openchamber"),
                    homeAssistant = connected.flag("home_assistant"),
                    worker = connected.flag("worker"),
                    listening = connected.flag("listening"),
                    known = true,
                    mandarin = connected.flag("mandarin"),
                ),
                vapid = vapid,
            )
        }

        suspend fun fetch(http: OkHttpClient, home: Credentials.Home): Hello {
            val request = Request.Builder()
                .url(home.url.resolve("v1/hello")!!)
                .header("Authorization", "Bearer ${home.key}")
                .build()
            return http.newCall(request).await { response ->
                if (response.code == 401) throw Unpaired()
                if (!response.isSuccessful) throw IOException("Bitty's server answered ${response.code}")
                parse(response.body.string())
            }
        }
    }
}

/** The server no longer knows this watch's key: it was unpaired in the console. */
class Unpaired : IOException("this watch isn't paired with Bitty's server any more")
