package cool.bitty.watch

import android.Manifest
import android.annotation.SuppressLint
import android.app.Application
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.SystemClock
import android.speech.SpeechRecognizer
import android.util.Log
import android.view.textclassifier.TextClassificationManager
import android.view.textclassifier.TextLanguage
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.snapshots.SnapshotStateMap
import androidx.core.content.edit
import cool.bitty.watch.ambient.Counts
import cool.bitty.watch.ambient.Uploads
import cool.bitty.watch.face.Face
import cool.bitty.watch.face.Mood
import cool.bitty.watch.hermes.Conversation
import cool.bitty.watch.server.Connected
import cool.bitty.watch.server.Credentials
import cool.bitty.watch.server.Hello
import cool.bitty.watch.server.Pairing
import cool.bitty.watch.server.Push
import cool.bitty.watch.server.Pushed
import cool.bitty.watch.server.Unpaired
import cool.bitty.watch.hermes.Hermes
import cool.bitty.watch.hermes.HermesRefused
import cool.bitty.watch.hermes.RunEvent
import cool.bitty.watch.voice.Ears
import cool.bitty.watch.voice.Heard
import cool.bitty.watch.voice.Listener
import cool.bitty.watch.voice.WorkerListener
import cool.bitty.watch.voice.WorkerVoice
import cool.bitty.watch.voice.OwnVoice
import cool.bitty.watch.voice.WatchVoice
import cool.bitty.watch.voice.english
import java.io.IOException
import java.util.Locale
import kotlin.coroutines.cancellation.CancellationException
import java.security.MessageDigest
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.isActive
import kotlinx.coroutines.MainScope
import kotlinx.coroutines.plus
import kotlinx.coroutines.async
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.channels.ReceiveChannel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import cool.bitty.watch.voice.labels
import cool.bitty.watch.wake.Address
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.selects.select
import kotlinx.coroutines.sync.Mutex
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import okhttp3.HttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

/** What the screen shows. */
data class Talk(
    val mood: Mood = Mood.Idle,
    /** played after one loop of [mood] */
    val then: Mood? = null,
    /** a line or two under the face: what Bitty hears, then what she says */
    val caption: String = "",
    /** the chat so far */
    val chat: List<Line> = emptyList(),
    /** what Bitty is hearing, until it's said */
    val hearing: String = "",
    /** Bitty's answer as it arrives, until it's done */
    val replying: String = "",
    val busy: Boolean = false,
    /** listening or speaking: the screen stays on; while Hermes works it may dim */
    val awake: Boolean = false,
    /** say replies out loud, not only show them */
    val speak: Boolean = true,
    /** paused for privacy: no microphone and no voice, whatever else is on;
     * every other setting stays as it is, for when she's back */
    val paused: Boolean = false,
    /** listen again for a follow-up after answering */
    val keepListening: Boolean = false,
    /** the watch's voice picked in Settings, if one was */
    val voice: String? = null,
    /** where Bitty hears the user: [WORKER] (the worker) or [WATCH] (the watch's own recognizer) */
    val hearOn: String = WORKER,
    /** where Bitty's voice is made: [WORKER] (the worker) or [WATCH] (the watch's own) */
    val speakOn: String = WORKER,
    /** the worker's voice picked in Settings, if one was */
    val workerVoice: String? = null,
    /** listening in the background all day, for the day's transcript */
    val ambient: Boolean = false,
    /** answering to her name, heard in the background */
    val wake: Boolean = false,
    /** the names she answers to */
    val wakeWords: List<String> = DEFAULT_NAMES,
    /** a language the user speaks to her besides English ([Languages]), or none */
    val secondLanguage: String? = null,
    /** the watch's voice for it, and the worker's, if one was picked */
    val voiceSecond: String? = null,
    val workerVoiceSecond: String? = null,
    /** she answers only the user's own voice when called or overhearing ([OwnVoice]) */
    val onlyMe: Boolean = false,
    /** the user's voice is learned on this watch */
    val voiceLearned: Boolean = false,
    /** the pages between her face and settings, in order ([Pages]) */
    val pages: List<String> = Pages.DEFAULT,
    /** the Bitty server this watch is paired with; null until it is */
    val home: String? = null,
    /** pairing with a server, while it goes on */
    val pairing: PairingStep? = null,
    /** what's connected to that server, as it last said */
    val connected: Connected = Connected(),
    /** the server speaks another protocol: this app needs updating */
    val outdated: Boolean = false,
    /** a server that forgot this watch, whose recordings not yet sent are kept for it */
    val heldFor: String? = null,
    /** what Hermes wants an OK for, while it waits */
    val approval: Approval? = null,
) {
    /** she says replies out loud now */
    val speaks: Boolean get() = speak && !paused
}

/** The name she answers to unless the console says others. */
val DEFAULT_NAMES = listOf("Bitty")

/** Where pairing with a server stands. */
sealed interface PairingStep {
    data object Asking : PairingStep

    /** the code to type in Bitty's console */
    data class Code(val code: String) : PairingStep

    data class Failed(val why: String) : PairingStep
}

/** Hermes waiting for a yes or no; it denies on its own at [deadline]
 * (elapsed realtime), if it said when. */
data class Approval(
    val runId: String,
    val request: RunEvent.Approval,
    val deadline: Long?,
    /** an answer is on its way: one at a time */
    val sending: Boolean = false,
) {
    val description: String get() = request.description
    val command: String get() = request.command
    val choices: List<String> get() = request.choices
}

/**
 * Bitty on the watch, for as long as the app runs: one exchange at a time
 * (listen, ask Hermes, answer), approvals and the chat. It lives
 * beyond the screen, so a long run carries on, in [BittyService], with the
 * wrist down.
 */
class Bitty(private val app: Application) {
    // a failure nothing else caught is logged, never the end of the process
    private val scope = MainScope() + CoroutineExceptionHandler { _, e -> Log.e(TAG, "unexpected failure", e) }
    private val settings = app.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    private val credentials = Credentials(app)
    private val listener = Listener(app) { Languages.of(effectiveSecond()) }
    private val wrist = Wrist(app)
    /** One client, so one pool of connections to home: [BittyService]'s uploads share it. */
    internal val http: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        // the events stream sends a keepalive every 10 s
        .readTimeout(45, TimeUnit.SECONDS)
        .build()
    private val commands = Commands(http)
    private val chamber = Chamber(http)
    private val shared = WatchSettings(http)
    private val pairing = Pairing(http)
    private var pairingJob: Job? = null
    private val syncing = Mutex()
    private val pushRegistering = Mutex()
    private val watchVoice = WatchVoice(app, scope)
    private val home: suspend () -> Credentials.Home? = { withContext(Dispatchers.IO) { credentials.load() } }
    private val workerVoice = WorkerVoice(app, http, home, watchVoice, onFailed = ::workerVoiceFailed)
    private val workerEars = WorkerListener(http, home, listener, onFailed = ::workerFailed) {
        state.update { it.copy(caption = localized("The worker didn’t hear me. Say it again?", "服务器未识别到，请再说一次。"), hearing = "") }
    }

    /** when the worker last didn't answer (elapsed realtime): for a while
     * after, the watch's own ears and voice are used straight away, rather
     * than each exchange waiting on it first (it's busy with the night's
     * transcripts, say) */
    @Volatile
    private var workerFailedAt: Long? = null
    @Volatile private var workerVoiceFailedAt: Long? = null

    private fun workerVoiceFailed() { workerVoiceFailedAt = SystemClock.elapsedRealtime() }

    private fun workerFailed() {
        workerFailedAt = SystemClock.elapsedRealtime()
    }
    private val ownVoice = OwnVoice(app)
    private val chat = ChatStore(ChatLog(app.filesDir.resolve("chat.json")), scope) { Log.w(TAG, "couldn't save the chat", it) }

    private val state = MutableStateFlow(
        Talk(
            speak = settings.getBoolean(SPEAK, true),
            paused = settings.getBoolean(PAUSED, false),
            keepListening = settings.getBoolean(KEEP_LISTENING, false),
            voice = english(settings.getString(VOICE, null)),
            ambient = settings.getBoolean(AMBIENT, false),
            wake = settings.getBoolean(WAKE, false),
            wakeWords = settings.getString(WAKE_WORDS, null)?.let { WatchSettings.names(it) } ?: DEFAULT_NAMES,
            secondLanguage = settings.getString(SECOND_LANGUAGE, null),
            voiceSecond = settings.getString(VOICE_SECOND, null),
            workerVoiceSecond = settings.getString(WORKER_VOICE_SECOND, null),
            pages = settings.getString(PAGES, null)?.let { Pages.current(WatchSettings.names(it)) } ?: Pages.DEFAULT,
            onlyMe = settings.getBoolean(ONLY_ME, false),
            voiceLearned = OwnVoice.learned(app),
            hearOn = settings.getString(HEAR_ON, WORKER)!!,
            speakOn = settings.getString(SPEAK_ON, WORKER)!!,
            workerVoice = settings.getString(WORKER_VOICE, null),
            connected = Connected.decode(settings.getString(CONNECTED, null)),
            heldFor = settings.getString(HELD_FOR, null),
        ),
    )
    val talk: StateFlow<Talk> = state.asStateFlow()

    private val loadedFace = MutableStateFlow<Face?>(null)
    val face: StateFlow<Face?> = loadedFace.asStateFlow()

    private val answers = MutableSharedFlow<Unit>(extraBufferCapacity = 1)

    /** An answer arrived, or Hermes asks for an OK: time to wake the screen. */
    val wake: SharedFlow<Unit> = answers.asSharedFlow()

    /** Set by the activity: Bitty is on screen, bright, not dimmed. */
    @Volatile
    var shown = false

    /** Set by the activity: her screen is up, maybe dimmed. */
    @Volatile
    var started = false

    /** Nothing going on: no exchange, nothing said, nothing asked. */
    val resting: Boolean get() =
        stage == Stage.Idle && speech?.isActive != true && state.value.approval == null && !microphone.isLocked

    /** Held by whoever has the microphone from the background recorder: a
     * question being heard, or the user reading to teach her their voice. */
    private val microphone = Mutex()

    private var job: Job? = null
    private var approvalTimer: Job? = null
    private var speech: Job? = null
    private var question: Job? = null

    /** An answer's sentences on their way to the voice, while it streams in;
     * a message of it at a time. */
    private var voiceOut: Channel<String>? = null
    private var voiceJob: Job? = null

    /** this answer isn't said: a tap hushed it */
    private var hushed = false

    /** the user thanked her, or is fond of her: her answer ends in love */
    private var fond = false
    private var stage = Stage.Idle
    private var hermes: Hermes? = null

    private enum class Stage { Idle, Listening, Thinking, Speaking }

    init {
        scope.launch { chat.chat.collect { lines -> state.update { it.copy(chat = lines) } } }
        // a mood played once before her rest settles into it once its loop is
        // done, so her face, shown again (after the dimmed screen), doesn't
        // play it over
        scope.launch {
            state.map { it.mood to it.then }.distinctUntilChanged().collectLatest { (mood, then) ->
                if (then != Mood.Idle) return@collectLatest
                val face = loadedFace.value ?: return@collectLatest
                delay(face.manifest.loopMs(mood))
                state.update { if (it.mood == mood && it.then == then) it.copy(mood = Mood.Idle, then = null) else it }
            }
        }
        scope.launch {
            loadedFace.value = withContext(Dispatchers.IO) { Face.load(app.assets) }
        }
        scope.launch {
            val home = withContext(Dispatchers.IO) { credentials.load() }
            state.update { it.copy(home = home?.url?.toString()) }
            if (home != null) refreshHello()
        }
        // OpenChamber first off: nothing to carry into the pages' order ([syncSettings])
        if (settings.contains(CHAMBER_FIRST) && !settings.getBoolean(CHAMBER_FIRST, false)) settings.edit { remove(CHAMBER_FIRST) }
    }

    /**
     * Pairs with the server at `typed` (its address, https:// assumed): the
     * watch makes a key, shows the code the server gives until the user types
     * it in Bitty's console, then keeps the key. Gives up when pairing closes.
     */
    fun pair(typed: String) {
        val debuggable = app.applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE != 0
        val url = Pairing.address(typed, debuggable)
        if (url == null) {
            state.update { it.copy(pairing = PairingStep.Failed("That isn't an https:// address.")) }
            return
        }
        pairingJob?.cancel()
        pairingJob = scope.launch {
            state.update { it.copy(pairing = PairingStep.Asking) }
            val key = Pairing.newKey()
            try {
                when (val asked = pairing.ask(url, android.os.Build.MODEL, key)) {
                    Pairing.Asked.Paired -> return@launch paired(url, key)
                    is Pairing.Asked.Code -> state.update { it.copy(pairing = PairingStep.Code(asked.code)) }
                }
                // the code stands on the server while the watch's network comes
                // and goes: only a minute without an answer gives up
                var unanswered = 0L
                while (true) {
                    delay(PAIR_POLL_MS)
                    val status = try {
                        pairing.status(url, key)
                    } catch (e: IOException) {
                        if (e is Pairing.Refused) throw e
                        unanswered += PAIR_POLL_MS
                        if (unanswered >= PAIR_GIVE_UP_MS) throw e
                        continue
                    }
                    unanswered = 0
                    when (status) {
                        Pairing.Status.Paired -> return@launch paired(url, key)
                        Pairing.Status.Waiting -> continue
                        Pairing.Status.Gone -> {
                            state.update { it.copy(pairing = PairingStep.Failed("Pairing closed before the code was typed.")) }
                            return@launch
                        }
                    }
                }
            } catch (e: Pairing.Refused) {
                state.update { it.copy(pairing = PairingStep.Failed(e.message.orEmpty())) }
            } catch (e: IOException) {
                Log.w(TAG, "couldn't pair", e)
                state.update { it.copy(pairing = PairingStep.Failed("I can't reach $url.")) }
            }
        }
    }

    /** Pairs at once with a one-time pass the console made (over adb). */
    suspend fun pairWithPass(url: HttpUrl, pass: String) {
        val key = Pairing.newKey()
        // a server that answers with a code didn't take the pass: the key isn't known there
        val asked = pairing.ask(url, android.os.Build.MODEL, key, adbPass = pass)
        if (asked != Pairing.Asked.Paired) throw Pairing.Refused(0, "the server didn't take the pass; make a new one in the console")
        paired(url, key)
    }

    fun cancelPairing() {
        pairingJob?.cancel()
        state.update { it.copy(pairing = null) }
    }

    private suspend fun paired(url: HttpUrl, key: String) {
        // nothing of a server paired before goes to this one: what was kept
        // for it (it forgot this watch, or the watch is paired with it still)
        // goes back to it; anything else is deleted
        val forServer = settings.getString(HELD_FOR, null) ?: withContext(Dispatchers.IO) { credentials.load()?.url?.toString() }
        withContext(Dispatchers.Main) {
            // nothing starts listening again meanwhile, and the last piece is
            // written before it's deleted or sent with the new key
            endListening()
            LiveMessages.stopForPairing(app)
            BittyService.quiet()
            forgetPairing(discard = forServer != url.toString())?.join()
        }
        withContext(Dispatchers.IO) { credentials.save(url, key) }
        settings.edit { remove(SETTINGS_AT).remove(VOICES_OFFERED).remove(HELD_FOR) }
        // nothing of the last pairing in memory either: its first sync would carry it over
        state.update { it.copy(home = url.toString(), pairing = null, heldFor = null, ambient = false, connected = Connected()) }
        refreshHello()
        syncSettings()
        LiveMessages.startIfWanted(app)
    }

    /**
     * Forgets the server: the watch shows pairing again. The user's own
     * choice (`discard`, after the unpair screen said so) deletes the
     * recordings not yet sent; a server that forgot this watch has them kept
     * for it, and they go to it if the watch pairs with it again.
     */
    fun unpair(discard: Boolean = true) {
        pairingJob?.cancel()
        val was = credentials.load()?.url?.toString()
        LiveMessages.stopForPairing(app)
        credentials.clear()
        forgetPairing(discard)
        if (discard) {
            // and the piece still being written when it was forgotten
            val forgotten = System.currentTimeMillis()
            scope.launch {
                BittyService.quiet()
                withContext(Dispatchers.IO) { deleteRecordings(until = forgotten) }
            }
        }
        // a second "forgotten" (another answer of the same server's) keeps what the first held
        val held = if (discard) null else (was ?: settings.getString(HELD_FOR, null))
        settings.edit { if (held == null) remove(HELD_FOR) else putString(HELD_FOR, held) }
        state.update { it.copy(home = null, pairing = null, connected = Connected(), ambient = false, heldFor = held) }
    }

    /** What belonged to the server paired before: listening all day stops
     * (and its opt-in, which a new server mustn't inherit), its recordings
     * not yet sent are deleted when `discard`, and its push registration
     * and keys are dropped, so its messages stop. Gives the deleting, under way. */
    private fun forgetPairing(discard: Boolean): Job? {
        serverKnows = null
        endListening()
        // up to a few hundred MB of pieces: not on the main thread
        val deleting = if (discard) System.currentTimeMillis().let { until -> scope.launch(Dispatchers.IO) { deleteRecordings(until) } } else null
        Push.unregister(app)
        settings.edit {
            remove(REGISTERED).remove(WATCH_ID).remove(CONNECTED)
            putBoolean(AMBIENT, false)
            putBoolean(WAKE, false)
            putString(SETTINGS_UNSENT, JsonObject(unsent() - "ambient" - "wake").toString())
        }
        return deleting
    }

    /** Listening in the background ends, all day and for her name, with
     * their opt-ins: a server paired next mustn't inherit an open microphone. */
    private fun endListening() {
        settings.edit { putBoolean(AMBIENT, false).putBoolean(WAKE, false) }
        state.update { it.copy(ambient = false, wake = false) }
        BittyService.stopListening()
        BittyService.listenForName(app, null)
    }

    /** Deletes the recordings not yet sent that began by `until` (epoch ms),
     * finished or not. */
    private fun deleteRecordings(until: Long) {
        BittyService.pieces(app).listFiles()?.forEach { piece ->
            val began = piece.name.take(13).toLongOrNull()
            if (began == null || began <= until) piece.delete()
        }
    }

    /** Asks the server what's connected, and registers for its pushes with
     * its key (again when the key changed: a reset server). */
    private suspend fun refreshHello() {
        val home = withContext(Dispatchers.IO) { credentials.load() } ?: return
        // an answer counts only for the pairing it was asked for: the watch
        // may have been unpaired, or paired anew, while it was on its way.
        // Checked and applied on the main thread, one answer at a time.
        fun current() = credentials.load() == home
        try {
            val hello = Hello.fetch(http, home)
            val taken = withContext(Dispatchers.Main) {
                if (!current()) return@withContext false
                settings.edit {
                    putString(CONNECTED, hello.connected.encode())
                    if (hello.watch == null) remove(WATCH_ID) else putString(WATCH_ID, hello.watch)
                }
                state.update { it.copy(connected = hello.connected, outdated = !hello.speaks) }
                askedHomeAt = SystemClock.elapsedRealtime()
                answerToName()
                true
            }
            if (taken && hello.vapid != null) withContext(Dispatchers.IO) {
                if (LiveMessages.wantsPush(app)) Push.register(app, hello.vapid)
                else if (Push.registration(app) != null) {
                    Push.unregister(app)
                    PushWork.register(app)
                }
            }
        } catch (_: Unpaired) {
            withContext(Dispatchers.Main) {
                if (current()) {
                    Log.w(TAG, "the server no longer knows this watch")
                    unpair(discard = false)
                }
            }
        } catch (e: IOException) {
            Log.w(TAG, "couldn't ask the server what's connected", e)
        }
    }

    /** Tells Bitty's server where its pushes reach this watch (the endpoint
     * [BittyPush] kept), or that they don't any more: when it or the key is
     * new, and once a day in case the server lost it. Whether home has it. */
    fun refreshPushTransport() { scope.launch { refreshPushRegistration() } }

    suspend fun refreshPushRegistration() {
        if (LiveMessages.wantsPush(app)) refreshHello()
        registerForMessages()
    }

    suspend fun registerForMessages(): Boolean = pushRegistering.withLock { registerCurrentEndpoint() }

    private suspend fun registerCurrentEndpoint(): Boolean {
        val home = withContext(Dispatchers.IO) { credentials.load() } ?: return true
        val kept = Push.registration(app).takeIf { LiveMessages.wantsPush(app) }
        val registration = fingerprint(kept?.let { "${it.endpoint}\n${it.p256dh}\n${it.auth}" } ?: "none", home)
        val day = System.currentTimeMillis() / DAY_MS
        if (settings.getString(REGISTERED, null) == "$registration@$day") {
            Push.confirm(app, kept, true)
            if (LiveMessages.prefersPush(app)) withContext(Dispatchers.Main) { LiveMessages.startIfWanted(app) }
            return true
        }
        val body = buildJsonObject {
            if (kept == null) {
                put("endpoint", JsonNull)
            } else {
                put("endpoint", kept.endpoint)
                put("keys", buildJsonObject { put("p256dh", kept.p256dh); put("auth", kept.auth) })
            }
        }.toString().toRequestBody(JSON)
        val request = Request.Builder()
            .url(home.url.resolve("v1/push/register")!!)
            .header("Authorization", "Bearer ${home.key}")
            .post(body)
            .build()
        val code = try {
            http.newCall(request).await { it.code }
        } catch (e: IOException) {
            Log.w(TAG, "couldn't register for messages", e)
            return false
        }
        if (credentials.load() != home || kept != Push.registration(app).takeIf { LiveMessages.wantsPush(app) }) return false
        return when (code) {
            in 200..299 -> {
                settings.edit { putString(REGISTERED, "$registration@$day") }
                Push.confirm(app, kept, true)
                if (LiveMessages.prefersPush(app)) withContext(Dispatchers.Main) { LiveMessages.startIfWanted(app) }
                Log.i(TAG, if (kept == null) "unregistered for messages" else "registered for messages")
                true
            }
            // refused (an endpoint on a push service the server doesn't send to):
            // asking again won't help; it's registered anew tomorrow
            in 400..499 -> {
                Push.confirm(app, kept, false)
                if (LiveMessages.prefersPush(app)) withContext(Dispatchers.Main) { LiveMessages.startIfWanted(app) }
                Log.w(TAG, "the server refused the registration ($code)")
                true
            }
            else -> false.also { Log.w(TAG, "couldn't register for messages: the server answered $code") }
        }
    }

    /** A push from the server, opened ([BittyPush]): what the user sees is
     * shown at once; what needs home is left to [PushWork]. */
    fun pushed(pushed: Pushed) {
        when (pushed) {
            is Pushed.Message -> scope.launch { message(pushed.title, pushed.text) }
            is Pushed.Item -> {
                // with its page off, none of OpenChamber's items reach the user here
                if (Pages.chamberOn(state.value.pages) && LiveMessages.firstItem(app, pushed.ref)) {
                    Alerts.buzz(app)
                    // on screen, her face asks for it once the list is fetched; off screen, a notification
                    if (!shown) Alerts.chamber(app, pushed.id, pushed.ref, pushed.title, pushed.text)
                }
                PushWork.chamber(app)
            }
            Pushed.Listed -> PushWork.chamber(app)
            Pushed.Settings -> PushWork.settings(app)
        }
    }

    /** A message from Bitty, unasked: written into the chat before this
     * returns (the process may be stopped right after), with a buzz; said
     * aloud when she's on screen and not busy, a notification when she isn't. */
    suspend fun message(title: String, text: String) {
        // shown first: the process may be stopped soon after a push
        withContext(Dispatchers.Main) {
            Alerts.buzz(app)
            if (!shown) Alerts.message(app, title, text)
        }
        // told before checking whether she may speak: telling may take a moment
        val language = languageOf(text, heardAs = null)
        try {
            chat.append(Line(mine = false, text = text))
        } catch (e: IOException) {
            // still shown and said; only a restart would lose it
            Log.w(TAG, "couldn't keep the message", e)
        }
        withContext(Dispatchers.Main) {
            if (shown && stage == Stage.Idle && !microphone.isLocked) speakAside(spokenPart(text), Mood.Happy, spoken = spoken(language))
        }
    }

    /**
     * Says something outside an exchange (a message, an approval's question), with the speaking face. One at a time: a new one,
     * a tap, or listening stops it, so Bitty never hears herself.
     */
    /** Says `text` apart from a reply, in `spoken`'s voice; `on` (WORKER or
     * WATCH) picks the voice when it's a voice's hello, rather than the one
     * Settings speaks with. */
    private fun speakAside(text: String, after: Mood? = null, on: String? = null, spoken: Spoken = spoken("en")): Job {
        speech?.cancel()
        return scope.launch {
            try {
                if (after != null) state.update { it.copy(mood = Mood.Speaking, then = null, caption = text) }
                sayOut(text, on, spoken)
            } finally {
                if (after != null) state.update { it.copy(mood = after, then = Mood.Idle) }
            }
        }.also { speech = it }
    }

    /** A tap on the face: talk when idle, stop listening or speaking, and
     * leave Hermes be while it works. */
    fun tap() {
        if (speech?.isActive == true) return speech!!.cancel()
        when (stage) {
            Stage.Idle -> start()
            Stage.Listening -> ears().stop()
            Stage.Speaking -> job?.cancel()
            // Hermes carries on; only the voice stops
            Stage.Thinking -> {
                hushed = true
                scope.launch { hush() }
            }
        }
    }

    fun clearChat() {
        state.update { it.copy(caption = "") }
        chat.clear()
    }

    fun setSpeak(speak: Boolean) {
        settings.edit { putBoolean(SPEAK, speak) }
        state.update { it.copy(speak = speak) }
        share(WatchSettings.change("speak", speak))
    }

    /** Pauses her for privacy, or brings her back: from Settings, while
     * she's on screen, where Android lets the microphone start again. */
    fun setPaused(on: Boolean) {
        if (on == state.value.paused) return
        settings.edit { putBoolean(PAUSED, on) }
        state.update { it.copy(paused = on) }
        pausedChanged(on, onScreen = true)
        share(WatchSettings.change("paused", on))
    }

    /** Paused: whatever she was hearing or saying stops, and the background
     * microphone closes. Back: it opens again for what's on (all day, her
     * name), which only she on screen can do; off screen, she asks to be opened. */
    private fun pausedChanged(paused: Boolean, onScreen: Boolean) {
        BittyTile.update(app)
        if (paused) {
            // what was being heard isn't sent; an answer under way still shows, unsaid
            if (stage == Stage.Listening) job?.cancel()
            // a sentence being read to learn the user's voice isn't kept
            reading.pause()
            voiceCapture.pause()
            speech?.cancel()
            if (stage != Stage.Idle) {
                hushed = true
                scope.launch { hush() }
            }
            // whatever it's asked for, and whoever asked (a restart too)
            BittyService.pause()
            return
        }
        if (MicGate.background(state.value).allDay) {
            if (onScreen) BittyService.listen(app) else Alerts.message(app, "Bitty", localized("Open me to start listening again.", "打开 Bitty 以恢复监听。"))
        }
        answerToName()
    }

    /** The pages between her face and settings, in order; shared with the console. */
    fun setPages(pages: List<String>) {
        pagesChanged(state.value.pages, pages)
        settings.edit { putString(PAGES, WatchSettings.names(pages)) }
        state.update { it.copy(pages = pages) }
        share(WatchSettings.change("pages", pages))
    }

    /** OpenChamber's page turned off: its notifications go too, as a tap on
     * one would have nowhere to open it. */
    private fun pagesChanged(before: List<String>, after: List<String>) {
        if (Pages.chamberOn(before) && !Pages.chamberOn(after)) Alerts.clearChamber(app, keep = emptyList())
    }

    /** Where Bitty hears the user: the worker (`server`) or the watch's own recognizer. */
    fun setHearOn(where: String) {
        settings.edit { putString(HEAR_ON, where) }
        state.update { it.copy(hearOn = where) }
        answerToName()
        share(WatchSettings.change("hearing", where))
    }

    /** Where Bitty's voice is made: the worker (`server`) or the watch's own. */
    fun setSpeakOn(where: String) {
        settings.edit { putString(SPEAK_ON, where) }
        state.update { it.copy(speakOn = where) }
        if (stage == Stage.Idle) speakAside(HELLO, on = where)
        share(WatchSettings.change("speaking", where))
    }

    /** Speaks with the worker's `voice` from now on, and says hello in it. */
    fun setWorkerVoice(voice: String) {
        settings.edit { putString(WORKER_VOICE, voice) }
        state.update { it.copy(workerVoice = voice) }
        if (stage == Stage.Idle) speakAside(HELLO, on = WORKER)
        share(WatchSettings.change("worker_voice", voice))
    }

    /** The worker's voices Settings offers: (id, name, about); empty when it can't be reached. */
    suspend fun workerVoices(language: String = "en"): List<Triple<String, String, String>> = try {
        val where = home() ?: return emptyList()
        workerVoice.voices(where, language)
    } catch (e: IOException) {
        Log.w(TAG, "couldn't ask for the worker's voices", e)
        emptyList()
    }

    fun setKeepListening(keep: Boolean) {
        settings.edit { putBoolean(KEEP_LISTENING, keep) }
        state.update { it.copy(keepListening = keep) }
        share(WatchSettings.change("follow_ups", keep))
    }

    /** A setting changed on the watch: the console's copy follows (in a
     * moment, with any changed right after it in one sync; or at the next
     * sync if home can't be reached). */
    private fun share(vararg changes: Pair<String, JsonElement>) {
        settings.edit { putString(SETTINGS_UNSENT, JsonObject(unsent() + changes).toString()) }
        sharing?.cancel()
        sharing = scope.launch {
            delay(SHARE_WAIT_MS)
            // once it's on its way, a later change waits for it rather than cutting it short
            withContext(NonCancellable) { syncSettings() }
        }
    }

    private var sharing: Job? = null

    /** The watch's changes not yet home, by the server's names; only
     * settings this build still has (one an older build changed, and that's
     * gone since, would wait for ever, or be refused with the rest). */
    private fun unsent(): JsonObject {
        val kept = settings.getString(SETTINGS_UNSENT, null)?.let { Json.parseToJsonElement(it).jsonObject } ?: return JsonObject(emptyMap())
        val known = WatchSettings.toJson(mine()).keys
        return JsonObject(kept.filterKeys { it in known })
    }

    /**
     * Brings the watch's settings and the console's together: the watch's
     * unsent changes go home, and what the console changed since the last
     * sync is taken, but for a setting changed on the watch meanwhile (that
     * goes home next). A change made on the watch while home was out of
     * reach wins when it gets there, even over a later one on the console:
     * changes carry no time of their own. When Bitty opens, when the server
     * says they changed, and after each change on the watch. `offer`: the
     * watch's voices go to the console too when they changed, which starts
     * the speech engine; not for a push, which must be quick.
     */
    suspend fun syncSettings(offer: Boolean = true) = withContext(Dispatchers.Main) {
        val home = withContext(Dispatchers.IO) { credentials.load() } ?: return@withContext false
        // a sync belongs to the pairing it started with: the watch may be
        // unpaired, or paired anew, while an answer is on its way, and the old
        // server's answer mustn't be written into the new pairing's prefs or
        // state (as refreshHello). Checked here on the main thread after each
        // answer, before anything is written, so unpair() can't come between.
        fun current() = credentials.load() == home
        syncing.withLock {
            try {
                // a server older than the watch refuses settings it doesn't
                // know: only those it has go (the rest wait for it to learn them)
                val first = settings.getString(SETTINGS_AT, null) == null
                val knows = serverKnows.takeUnless { first } ?: shared.fetch(home).knows
                if (!current()) return@withLock false
                val sent = JsonObject(unsent().filterKeys { it in knows })
                // OpenChamber first, this watch's own before the pages' order
                // was shared: offered as the order once the server keeps one,
                // as the first sync offers the watch's settings, so an order
                // already set on the console stays
                val chamberFirst = settings.getBoolean(CHAMBER_FIRST, false) && Pages.KEY in knows
                val unset = if (chamberFirst) mine().copy(pages = listOf(Pages.AGENTS, Pages.CHAT)) else mine()
                val remote = when {
                    // the first time, the server learns the watch's settings, for
                    // any the console hasn't set
                    first || chamberFirst -> shared.send(home, sent, unset = unset, knows = knows)
                    sent.isEmpty() -> shared.fetch(home)
                    else -> shared.send(home, sent)
                }
                if (!current()) return@withLock false
                serverKnows = remote.knows
                if (chamberFirst) settings.edit { remove(CHAMBER_FIRST) }
                val left = WatchSettings.unsent(unsent(), sent)
                settings.edit { putString(SETTINGS_UNSENT, left.toString()) }
                if (remote.changedAt != settings.getString(SETTINGS_AT, null)) {
                    take(WatchSettings.merged(remote.settings, mine(), left.keys))
                    settings.edit { putString(SETTINGS_AT, remote.changedAt) }
                }
                // offered again when the second language changes, for its voices;
                // a server from before second languages keeps English's only,
                // and drops their language: offered again once it knows it
                val aware = "second_language" in remote.knows
                val languages = if (aware) listOfNotNull("en", state.value.secondLanguage) else listOf("en")
                val offered = WatchSettings.names(languages) + if (aware) "" else " to an older server"
                if (offer && settings.getString(VOICES_OFFERED, null) != offered) offerVoices(home, languages, offered, ::current)
                true
            } catch (e: IOException) {
                Log.w(TAG, "couldn't sync the settings", e)
                false
            }
        }
    }

    /** the settings Bitty's server has, as it last said */
    private var serverKnows: Set<String>? = null

    private fun mine() = state.value.let {
        Shared(
            it.speak, it.keepListening, it.voice, it.ambient, it.hearOn, it.speakOn, it.workerVoice, it.wake, it.wakeWords,
            it.secondLanguage, it.voiceSecond, it.workerVoiceSecond, it.onlyMe, it.pages, it.paused,
        )
    }

    /** The console's settings, taken. Listening in the background can only
     * start while Bitty is on screen: if she isn't, the user is asked to open her. */
    private fun take(theirs: Shared) {
        val before = mine()
        pagesChanged(before.pages, theirs.pages)
        settings.edit {
            putBoolean(SPEAK, theirs.speak)
            putBoolean(KEEP_LISTENING, theirs.followUps)
            putString(VOICE, theirs.voice)
            putBoolean(AMBIENT, theirs.ambient)
            putString(HEAR_ON, theirs.hearing)
            putString(SPEAK_ON, theirs.speaking)
            putString(WORKER_VOICE, theirs.workerVoice)
            putBoolean(WAKE, theirs.wake)
            putString(WAKE_WORDS, WatchSettings.names(theirs.wakeWords))
            putString(SECOND_LANGUAGE, theirs.secondLanguage)
            putString(VOICE_SECOND, theirs.voiceSecond)
            putString(WORKER_VOICE_SECOND, theirs.workerVoiceSecond)
            putString(PAGES, WatchSettings.names(theirs.pages))
            putBoolean(ONLY_ME, theirs.onlyMe)
            putBoolean(PAUSED, theirs.paused)
        }
        state.update {
            it.copy(
                paused = theirs.paused,
                speak = theirs.speak, keepListening = theirs.followUps, voice = english(theirs.voice), ambient = theirs.ambient,
                hearOn = theirs.hearing, speakOn = theirs.speaking, workerVoice = theirs.workerVoice,
                wake = theirs.wake, wakeWords = theirs.wakeWords,
                secondLanguage = theirs.secondLanguage, voiceSecond = theirs.voiceSecond,
                workerVoiceSecond = theirs.workerVoiceSecond, onlyMe = theirs.onlyMe, pages = theirs.pages,
            )
        }
        // switched on from the console, with no voice to tell: said once, on the watch
        if (theirs.onlyMe && !before.onlyMe && !OwnVoice.learned(app)) {
            Alerts.message(app, "Bitty", "Only my voice is on, but I don't know your voice yet: Settings, Learn my voice. Till then, only taps.")
        }
        if (theirs.paused != before.paused) return pausedChanged(theirs.paused, onScreen = shown)
        when {
            theirs.paused -> {}
            theirs.ambient && !before.ambient ->
                if (shown) BittyService.listen(app) else Alerts.message(app, "Bitty", localized("Open me to start listening all day.", "打开 Bitty 以开始全天监听。"))
            !theirs.ambient && before.ambient -> BittyService.stopListening()
        }
        if (theirs.wake && !before.wake && !shown && wakeNames() != null) {
            Alerts.message(app, "Bitty", localized("Open me so I can answer to my name.", "打开 Bitty 以启用唤醒。"))
        } else {
            answerToName()
        }
    }

    /** Offers the watch's voices to `home`'s console; noted as offered only
     * while `current` (the sync's pairing is still the watch's). */
    private suspend fun offerVoices(home: Credentials.Home, languages: List<String>, offer: String, current: () -> Boolean) {
        val offered = languages.flatMap { language ->
            watchVoice.voices(language).let { voices ->
                labels(voices).let { named -> voices.map { Triple(it.name, named.getValue(it.name), language) } }
            }
        }
        if (offered.isEmpty()) return
        shared.offerVoices(home, offered)
        if (current()) settings.edit { putString(VOICES_OFFERED, offer) }
    }

    /** What OpenChamber, on the laptop, waits on the user for. */
    val chamberWaiting: StateFlow<Waiting> = chamber.waiting

    private val chamberOpened = MutableStateFlow<String?>(null)

    /** The OpenChamber item open on its page, by ref. Kept here, with the
     * user's half-filled answers ([chamberDraft]), so swiping between pages, the
     * screen dimming or the pages' order changing loses neither. */
    val chamberOpen: StateFlow<String?> = chamberOpened.asStateFlow()

    private val chamberDrafts = mutableMapOf<String, SnapshotStateMap<String, JsonElement>>()

    fun openChamber(ref: String?) {
        chamberOpened.value = ref
    }

    /** The user's answers so far to item `ref`, until it's answered. */
    fun chamberDraft(ref: String): SnapshotStateMap<String, JsonElement> =
        chamberDrafts.getOrPut(ref) { mutableStateMapOf() }

    /** Asks the server again what OpenChamber waits on, unless it said it
     * has no OpenChamber. */
    fun refreshChamber() {
        if (state.value.connected.let { it.known && !it.agents }) return
        scope.launch {
            val home = withContext(Dispatchers.IO) { credentials.load() } ?: return@launch
            try {
                chamber.refresh(home)
                Alerts.clearChamber(app, keep = chamber.waiting.value.items.map { it.id })
            } catch (e: IOException) {
                Log.w(TAG, "couldn't ask home what the agents wait on", e)
            }
        }
    }

    /** The user's answer to something OpenChamber waits on; `after` gets null when
     * it's done, or what went wrong (already answered elsewhere, say). */
    fun answerChamber(
        item: ChamberItem, action: String, values: Map<String, JsonElement>, after: (done: String?, failed: String?) -> Unit,
    ) {
        scope.launch {
            val home = withContext(Dispatchers.IO) { credentials.load() }
            if (home == null) {
                after(null, "This watch isn't paired with a Bitty yet.")
                return@launch
            }
            try {
                val done = chamber.answer(home, item, action, values)
                chamberDrafts.remove(item.ref)
                Alerts.clearChamber(app, item.id)
                after(done, null)
            } catch (e: Chamber.Gone) {
                chamberDrafts.remove(item.ref)
                Alerts.clearChamber(app, item.id)
                refreshChamber()
                after(null, "Already answered elsewhere.")
            } catch (e: IOException) {
                Log.w(TAG, "couldn't answer what waits", e)
                after(null, e.message?.takeIf { it.isNotBlank() } ?: "Couldn't reach home. Try again.")
            }
        }
    }

    /**
     * The server says OpenChamber's list changed (after a new item was shown,
     * [pushed]): the list is fetched, and an item answered elsewhere has its
     * notification cleared (on screen, her face and OpenChamber's page show
     * the list instead). Run by [PushWork].
     */
    suspend fun chamberRefresh() {
        val home = withContext(Dispatchers.IO) { credentials.load() } ?: return
        try {
            chamber.refresh(home)
        } catch (e: IOException) {
            // its notifications stay until the list is fetched
            Log.w(TAG, "couldn't ask home what the agents wait on", e)
            return
        }
        // something waits, but the watch last heard no agent was connected (a
        // computer connected on the console since): what's connected is asked
        // again, so the Agents page shows now rather than at the next opening
        if (chamber.waiting.value.items.isNotEmpty() && !state.value.connected.agents) refreshHello()
        withContext(Dispatchers.Main) {
            // with its page off, none of OpenChamber's items reach the user here
            val on = Pages.chamberOn(state.value.pages)
            Alerts.clearChamber(app, keep = if (on) chamber.waiting.value.items.map { it.id } else emptyList())
        }
    }

    /** Recover still-pending items on stream reconnect, or old-server polling. */
    suspend fun backgroundMessagesSync(syncSettingsToo: Boolean): Boolean {
        val home = withContext(Dispatchers.IO) { credentials.load() } ?: return false
        val settingsSynced = try { !syncSettingsToo || syncSettings(offer = false) } catch (_: IllegalArgumentException) { false }
        try {
            chamber.refresh(home)
        } catch (e: IOException) {
            Log.i(TAG, "background board refresh unavailable: ${e.javaClass.simpleName}")
            return false
        } catch (_: IllegalArgumentException) {
            Log.i(TAG, "invalid background board response")
            return false
        }
        if (credentials.load() != home) return false
        if (chamber.waiting.value.items.isNotEmpty() && !state.value.connected.agents) refreshHello()
        val on = Pages.chamberOn(state.value.pages)
        val items = chamber.waiting.value.items
        Alerts.clearChamber(app, keep = if (on) items.map { it.id } else emptyList())
        for (item in items) {
            if (on && LiveMessages.firstItem(app, item.ref)) {
                Alerts.buzz(app)
                if (!shown) Alerts.chamber(app, item.id, item.ref, item.title, item.text)
            }
        }
        return settingsSynced
    }

    /** What the server does at once, Bitty's proposals among it: for Settings. */
    val commandsKnown: StateFlow<Known> = commands.known

    /** Asks the server again what it does, for Settings. */
    fun refreshCommands() = withHome("couldn't ask home for the commands") { commands.learn(it, now = true) }

    /** The user's yes to a command Bitty proposed: it runs from now on. */
    fun approveCommand(id: String) = withHome("I couldn't reach home to approve it. Try again.") {
        commands.approve(it, id)
    }

    /** The user's no to a command Bitty proposed, or one they approved dropped. */
    fun removeCommand(id: String) = withHome("I couldn't reach home to remove it. Try again.") {
        commands.remove(it, id)
    }

    /** Switches one of Bitty's commands on or off. */
    fun enableCommand(id: String, on: Boolean) = withHome("I couldn't reach home to switch it. Try again.") {
        commands.enable(it, id, on)
    }

    /** New phrases for one of Bitty's commands, as typed: commas between them. */
    fun rephraseCommand(id: String, typed: String) {
        val phrases = Commands.phrases(typed)
        if (phrases.isEmpty()) return
        withHome("I couldn't change its phrases") { commands.rephrase(it, id, phrases) }
    }

    private fun withHome(failed: String, act: suspend (Credentials.Home) -> Unit) {
        scope.launch {
            val home = withContext(Dispatchers.IO) { credentials.load() } ?: return@launch
            try {
                act(home)
            } catch (e: IOException) {
                Log.w(TAG, failed, e)
                say(Line(mine = false, text = "$failed (${e.message})."))
            }
        }
    }

    /** Turns listening in the background on or off; called from Settings,
     * while Bitty is on screen, where Android lets it start. */
    fun setAmbient(on: Boolean) {
        settings.edit { putBoolean(AMBIENT, on) }
        state.update { it.copy(ambient = on) }
        if (MicGate.background(state.value).allDay) BittyService.listen(app) else BittyService.stopListening()
        share(WatchSettings.change("ambient", on))
    }

    /** The names she answers to now ([MicGate.names]). */
    private fun wakeNames(): List<String>? = MicGate.names(state.value)

    /** The background microphone listens for her names as they are now;
     * `again`, even if unchanged (she's opened: the service may be gone).
     * What it listens for is the service's to say ([MicRequests]), not a
     * copy here: a sticky restart brings its names back without Bitty, and
     * a copy left null then made Pause, or her name turned off, look like
     * no change, leaving the recorder on. */
    private fun answerToName(again: Boolean = false) {
        BittyService.listenForName(app, wakeNames(), again)
    }

    /** An overheard question let go: back to resting, as if nothing was heard. */
    private fun quietly(why: String): Boolean {
        traceCall(why)
        state.update { it.copy(mood = Mood.Idle, then = null, caption = "", replying = "") }
        return false
    }

    /** A second language the user speaks to her ([Languages]), or none. Its
     * voices start at the defaults: those picked were the last language's
     * (the server clears them the same way for a change from the console). */
    fun setSecondLanguage(code: String?) {
        if (code == "zh" && !state.value.connected.mandarin) return
        if (code == state.value.secondLanguage) return
        settings.edit { putString(SECOND_LANGUAGE, code).remove(VOICE_SECOND).remove(WORKER_VOICE_SECOND) }
        state.update { it.copy(secondLanguage = code, voiceSecond = null, workerVoiceSecond = null) }
        // in one change, superseding voices picked for the last language and not yet sent
        share(
            WatchSettings.change("second_language", code),
            WatchSettings.change("voice_second", null as String?),
            WatchSettings.change("worker_voice_second", null as String?),
        )
    }

    /** The watch's voice for the second language, and says hello in it. */
    fun setVoiceSecond(voice: String) {
        settings.edit { putString(VOICE_SECOND, voice) }
        state.update { it.copy(voiceSecond = voice) }
        helloInSecond(WATCH)
        share(WatchSettings.change("voice_second", voice))
    }

    /** The worker's voice for the second language, and says hello in it. */
    fun setWorkerVoiceSecond(voice: String) {
        settings.edit { putString(WORKER_VOICE_SECOND, voice) }
        state.update { it.copy(workerVoiceSecond = voice) }
        helloInSecond(WORKER)
        share(WatchSettings.change("worker_voice_second", voice))
    }

    private fun helloInSecond(on: String) {
        val language = Languages.of(state.value.secondLanguage) ?: return
        if (stage == Stage.Idle) speakAside(language.hello, on = on, spoken = spoken(language.code))
    }

    /** How a message in `language` (Whisper's code) is said: that language's
     * voices as picked now, a worker voice of another language not among them. */
    private fun spoken(language: String): Spoken = state.value.let { talk ->
        val second = Languages.of(effectiveSecond())?.takeIf { it.code == language }
        if (second == null) {
            Spoken(null, talk.voice, talk.workerVoice)
        } else {
            Spoken(second, talk.voiceSecond, talk.workerVoiceSecond?.takeIf(second::speaks) ?: second.workerVoice)
        }
    }

    /** Answers only the user's own voice when called or overhearing. */
    fun setOnlyMe(on: Boolean) {
        settings.edit { putBoolean(ONLY_ME, on) }
        state.update { it.copy(onlyMe = on) }
        share(WatchSettings.change("only_me", on))
    }

    /** One sentence the user reads to teach her their voice: from its first
     * word to a pause, the background microphone stepping aside meanwhile;
     * null when nothing was heard, or she's paused (before or while it's read). */
    suspend fun readAloud(): ByteArray? = withContext(Dispatchers.Main) {
        // not while she listens to a question
        if (!microphone.tryLock()) return@withContext null
        try {
            reading.run {
                // inside the try: Pause may end it while the recorder lets go
                try {
                    BittyService.hold()
                    workerEars.recordOnce()?.takeIf { it.isNotEmpty() }
                } finally {
                    BittyService.release()
                }
            }
        } finally {
            microphone.unlock()
        }
    }

    /** A manual hold is not an exchange: its recognised words are only a
     * review draft, never a command or question. Only the screen can send it. */
    private val voiceCapture = MicGate.Capture { !shown || !MicGate.mayCapture(state.value) }
    private var drafting = false

    internal fun cancelVoiceCapture() { voiceCapture.pause() }

    internal suspend fun voiceDraft(hold: VoiceHold, recognizing: () -> Unit): VoiceDraft = withContext(Dispatchers.Main) {
        if (!shown || !MicGate.mayCapture(state.value) || hold.cancelled || stage != Stage.Idle || state.value.busy || state.value.approval != null)
            return@withContext VoiceDraft.Cancelled
        if (app.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED)
            return@withContext VoiceDraft.NoMicrophone
        if (!MicGate.mayHaveWorker(state.value.connected)) return@withContext VoiceDraft.NoWorker
        if (!microphone.tryLock()) return@withContext VoiceDraft.Cancelled
        drafting = true
        speech?.cancel()
        state.update { it.copy(busy = true, awake = true) }
        try {
            voiceCapture.run {
                // Do not let a prior notification answer enter this recording.
                speech?.cancelAndJoin()
                val expected = home() ?: return@run VoiceDraft.NoWorker
                if (!shown || hold.cancelled) return@run VoiceDraft.Cancelled
                if (!hold.active) return@run VoiceDraft.NoSpeech
                val pcm = try {
                    BittyService.hold()
                    if (!shown || !MicGate.mayCapture(state.value)) return@run VoiceDraft.Cancelled
                    workerEars.recordHeld(hold) { shown && MicGate.mayCapture(state.value) }
                } finally {
                    BittyService.release()
                }
                if (!shown || !MicGate.mayCapture(state.value) || hold.cancelled) return@run VoiceDraft.Cancelled
                if (pcm == null) return@run VoiceDraft.NoMicrophone
                if (pcm.isEmpty()) return@run VoiceDraft.NoSpeech
                // At the hard recording limit, close the microphone but
                // wait for a deliberate release before uploading even once.
                if (withTimeoutOrNull(10_000L) { hold.awaitRelease() } != true ||
                    !shown || !MicGate.mayCapture(state.value) || hold.cancelled)
                    return@run VoiceDraft.Cancelled
                recognizing()
                val heard = workerEars.hearDraft(expected, pcm)
                val words = heard?.text?.trim()
                if (!shown || !MicGate.mayCapture(state.value) || hold.cancelled || home() != expected)
                    return@run VoiceDraft.Cancelled
                when {
                    words == null -> VoiceDraft.RecognitionFailed
                    words.isEmpty() -> VoiceDraft.NoSpeech
                    else -> VoiceDraft.Review(words, heard?.language)
                }
            } ?: VoiceDraft.Cancelled
        } finally {
            drafting = false
            state.update { it.copy(busy = false, awake = false) }
            microphone.unlock()
        }
    }

    /** the sentence being read to learn the user's voice: refused while
     * paused, and ended when Pause turns on ([pausedChanged]) */
    private val reading = MicGate.Capture { state.value.paused }

    /** Learns the user's voice from what they read; false when it couldn't. */
    suspend fun learnVoice(clips: List<ByteArray>): Boolean {
        val learned = withContext(Dispatchers.Default) { ownVoice.learn(clips) }
        state.update { it.copy(voiceLearned = OwnVoice.learned(app)) }
        return learned
    }

    fun forgetVoice() {
        ownVoice.forget()
        state.update { it.copy(voiceLearned = false) }
    }

    /** Turns answering to her name on or off; from Settings, while Bitty is
     * on screen, where Android lets the microphone start. */
    fun setWake(on: Boolean) {
        settings.edit { putBoolean(WAKE, on) }
        state.update { it.copy(wake = on) }
        answerToName()
        share(WatchSettings.change("wake", on))
    }

    /** Bitty is on screen: listening in the background starts again (or is
     * mended) if it's on, whatever was recorded but not sent goes home, and
     * what's connected, OpenChamber and the settings are asked again, at
     * most every few minutes (each wrist raise resumes her; a change at home
     * comes by push meanwhile), or now with changes of the watch's waiting. */
    fun opened() {
        Alerts.clearReopen(app)
        Alerts.clearCalled(app)
        scope.launch {
            // read here: just after the process starts, the state hasn't it yet
            if (withContext(Dispatchers.IO) { credentials.load() } == null) return@launch
            if (MicGate.background(state.value).allDay) BittyService.listen(app)
            answerToName(again = true)
            val stale = askedHomeAt.let { it == null || SystemClock.elapsedRealtime() - it > ASK_HOME_MS }
            if (stale) {
                refreshHello()
                refreshChamber()
                if (LiveMessages.prefersPush(app)) scope.launch { PushRecovery.opened(app, this@Bitty) }
            }
            if (stale || unsent().isNotEmpty()) syncSettings()
            if (withContext(Dispatchers.IO) { Uploads.waiting(BittyService.pieces(app)).isNotEmpty() }) BittyService.drain(app)
        }
    }

    /** when home last said what's connected (elapsed realtime) */
    private var askedHomeAt: Long? = null

    /** The voices Settings offers. */
    suspend fun voices(language: String = "en") = watchVoice.voices(language)

    /** Speaks with `voice` from now on, and says hello in it. */
    fun setVoice(voice: String) {
        settings.edit { putString(VOICE, voice) }
        state.update { it.copy(voice = voice) }
        if (stage == Stage.Idle) speakAside(HELLO, on = WATCH)
        share(WatchSettings.change("voice", voice))
    }

    /** Starts listening, ending whatever was going on. */
    fun start() = launchExchange(typed = null)

    /** when the background microphone last heard her name (elapsed realtime), until what follows it comes */
    private var named: Long? = null

    /**
     * The background microphone's spotter heard her name ([BittyService]),
     * unless she's busy: nothing shows yet. What's said around it comes once
     * the speaker pauses ([heardAfterName]), and only its transcript says
     * whether it was her name (the spotter takes "Betty" for it too).
     */
    fun heardName() {
        if (!resting) {
            Log.i(TAG, "her name: heard while busy")
            return
        }
        named = SystemClock.elapsedRealtime()
    }

    /** What was said around her name (16 kHz PCM), once the speaker paused;
     * the speaker's own from byte `fromName` on. */
    fun heardAfterName(pcm: ByteArray, fromName: Int) {
        val at = named ?: return
        named = null
        // paused as the name was heard: what followed isn't hers to hear
        if (state.value.paused) return
        if (SystemClock.elapsedRealtime() - at > NAME_WAIT_MS || stage != Stage.Idle) {
            Log.i(TAG, "her name: dropped, ${if (stage != Stage.Idle) "busy" else "what followed came too late"}")
            return
        }
        launchExchange(typed = null, spoken = pcm, fromName = fromName)
    }

    /** Her face on screen, from the background, when her name is heard. A
     * service can start her only in a task of its own; she's singleTask, so
     * that's the one task she has, never another in the recent apps. */
    @SuppressLint("WearRecents")
    private fun openFace() {
        try {
            app.startActivity(
                Intent(app, BittyActivity::class.java)
                    .setAction(BittyActivity.SHOW)
                    .putExtra(BittyActivity.FACE, true)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            )
        } catch (e: RuntimeException) {
            Log.w(TAG, "can't come on screen", e)
        }
    }

    /** Asks Bitty something typed, ending whatever was going on. */
    fun ask(text: String) {
        val words = text.trim()
        if (words.isNotEmpty()) launchExchange(typed = words)
    }

    /** Explicitly confirmed text, from final ASR only. */
    internal fun askVoiceDraft(draft: VoiceDraft.Review) {
        if (!shown || !MicGate.mayCapture(state.value) || state.value.busy || state.value.approval != null) return
        val words = draft.text.trim()
        if (words.isNotEmpty()) launchExchange(typed = words, typedLanguage = draft.language)
    }

    /** Answers Hermes's approval of `request`, the one on screen when it was
     * tapped: once, session or deny. One answer at a time; one that doesn't
     * get through leaves the question up to try again; a tap on a question
     * that has since changed is dropped. */
    fun approve(request: RunEvent.Approval, choice: String) {
        val approval = state.value.approval?.takeIf { it.request == request && !it.sending } ?: return
        val hermes = hermes ?: return
        state.update { it.copy(approval = it.approval?.copy(sending = true)) }
        speech?.cancel()
        scope.launch {
            val said = when (choice) {
                "once" -> "Allowed once."
                "session" -> "Allowed for this session."
                else -> "Denied."
            }
            try {
                hermes.approve(approval.runId, approval.request, choice)
                stillTalking()
                say(Line(mine = true, text = said))
                endApproval(approval.request)
            } catch (e: IOException) {
                val assistant = state.value.connected.assistantName
                say(Line(mine = false, text = "$assistant didn't take the answer (${e.message}). Try again."))
                state.update {
                    if (it.approval?.request == approval.request) it.copy(approval = it.approval.copy(sending = false)) else it
                }
            }
        }
    }

    private fun launchExchange(typed: String?, spoken: ByteArray? = null, fromName: Int = 0, typedLanguage: String? = null) {
        // A new external ask can cancel a foreground capture, never overlap
        // with it or start an exchange on its partial results.
        if (drafting) {
            cancelVoiceCapture()
            return
        }
        // paused: nothing is heard, only typed
        if (typed == null && !MicGate.mayCapture(state.value)) {
            show(Mood.Sleepy, localized("I'm paused. Turn Pause off to talk.", "已暂停，请关闭暂停后再说话。"), inChat = false)
            return
        }
        val previous = job
        previous?.cancel()
        speech?.cancel()
        job = scope.launch {
            // the last one's cleanup (its service, its question) is done
            // before this one starts, never after
            previous?.join()
            try {
                exchange(typed, spoken, fromName, typedLanguage)
            } finally {
                stage = Stage.Idle
                // quiet before anything else starts: the next exchange listens
                withContext(NonCancellable) { hush() }
                endApproval()
                BittyService.working(app, false)
                Alerts.clearCalled(app)
                // stopped by a tap or a new exchange: nothing left to show
                val stopped = !currentCoroutineContext().isActive
                state.update {
                    it.copy(busy = false, awake = false, hearing = "", replying = "", caption = if (stopped) "" else it.caption)
                }
            }
            // the last words fade from the face; the chat keeps them
            delay(CAPTION_MS)
            state.update { it.copy(caption = "") }
        }
    }

    /** Listens for what to ask, unless it's `typed`, then asks Hermes and
     * answers; with follow-ups on, listens again while Bitty is on screen and
     * the user's wrist is up. A follow-up is overheard: Hermes lets one that isn't
     * meant for her pass (see [Overheard]), and it never goes straight to a
     * command or Home Assistant: a command's phrase said to someone else
     * mustn't run it. */
    private suspend fun exchange(typed: String?, spoken: ByteArray? = null, fromName: Int = 0, typedLanguage: String? = null) {
        call = 0
        val home = withContext(Dispatchers.IO) { credentials.load() }
        if (home == null) {
            show(Mood.Surprised, localized("Pair me with your Bitty first.", "请先配对 Bitty 服务器。"))
            return
        }
        // a server that speaks another protocol would only fail each request, unexplained
        if (state.value.outdated) {
            show(Mood.Surprised, localized("Update me: your Bitty is newer than this app.", "服务器版本较新，请更新手表应用。"))
            return
        }
        state.update { it.copy(home = home.url.toString()) }
        // while the user talks; what they say waits on it only briefly, if at all
        val learning = scope.async { commands.learn(home) }
        // what Hermes is to judge as maybe not for her (a follow-up, her name
        // mid-sentence), with what he's told of it; such never runs a command
        var judged: String? = null
        var taken: () -> Unit = {}
        var words = when {
            typed != null -> typed.also { answeringIn = languageOf(it, heardAs = typedLanguage) }
            spoken != null -> {
                this.call = ++calls
                val call = called(spoken, fromName) ?: return
                judged = call.judged
                taken = call.taken
                answeringIn = call.language
                call.words
            }
            else -> listen(followUp = false)?.also { answeringIn = heardIn }
        } ?: run {
            traceCall("nothing said after her name")
            return
        }
        withTimeoutOrNull(LEARN_WAIT_MS) { learning.await() }
        while (true) {
            fond = Thanks.said(words)
            val command = if (judged != null) null else commands.match(words)
            val done = when {
                command != null -> runCommand(home, words) { commands.run(home, command) }
                judged == null && commands.mightBeHome(words) -> runCommand(home, words) { commands.home(home, words) }
                else -> false
            }
            if (!done && !state.value.connected.hermes) {
                say(Line(mine = true, text = words))
                answerWith(Mood.Surprised, localized("No assistant is connected to this Bitty, so I can only run its commands.", "Bitty 尚未连接助手，目前只能运行已配置的命令。"))
                return
            }
            // one Hermes let pass ends it, like a follow-up that heard nothing
            if (!done && !askHermes(home, words, judged, taken)) return
            // a follow-up goes only to Hermes: without it, what's overheard has nowhere to go
            if (!state.value.keepListening || !shown || !state.value.connected.hermes) return
            words = listen(followUp = true) ?: return
            answeringIn = heardIn
            judged = Overheard.INSTRUCTIONS
            taken = {}
        }
    }

    /** What a call by her name asks: the words, and whether Hermes is to
     * judge them (her name later in a sentence) and what's done once he takes
     * them; null when it isn't a call after all, or not the user's. */
    private class Call(val words: String?, val language: String, val judged: String? = null, val taken: () -> Unit = {})

    private suspend fun called(spoken: ByteArray, fromName: Int): Call? {
        // seconds of 16 kHz 16-bit: how long she waited, to follow slow calls
        traceCall(String.format(Locale.ROOT, "%.1f s heard, %.1f s from her name", spoken.size / 32_000f, (spoken.size - fromName) / 32_000f))
        // her voice alone, when the user asked for that: told from her name
        // on, as what was said before it may be someone else's, and a clip
        // mixed with another voice scores lower (a doubtful one fails closed)
        if (!fromTheUser(spoken.copyOfRange(fromName, spoken.size))) {
            calledOutcome("not-them")
            return null
        }
        // unheard, it can't be told from a false start: dropped
        val words = hearSpoken(spoken) ?: run {
            calledOutcome("unheard")
            return null
        }
        val heard = words.text
        val language = languageOf(heard, words.language)
        traceCall("heard ${heard.length} characters, in $language")
        return when (val to = Address.of(heard, state.value.wakeWords, hindi = state.value.secondLanguage == "hi")) {
            Address.Nobody -> {
                calledOutcome("no-name")
                null
            }
            is Address.Named -> {
                calledOutcome("named")
                // only Hermes may judge it; without him it goes nowhere
                if (!state.value.connected.hermes) {
                    traceCall("no Hermes to judge it")
                    null
                } else {
                    Call(to.said, language, Overheard.CALLED, ::comeUp)
                }
            }
            is Address.ToHer -> {
                calledOutcome("to-her")
                comeUp()
                // her name alone: what follows is heard as a call is, checked the same way
                to.rest.ifBlank { null }?.let { Call(it, language) } ?: run {
                    traceCall("her name alone: listening for the rest")
                    Call(listen(followUp = false, called = true), heardIn)
                }
            }
        }
    }

    /** What came of a call by her name: counted for the server's battery.log,
     * and logged (never the words) to follow one call in logcat. */
    private fun calledOutcome(outcome: String) {
        Counts.called(outcome)
        traceCall(outcome)
    }

    /** Logs a step of the call by her name being followed, by its number
     * (never what was said), so one call can be followed in logcat. */
    private fun traceCall(step: String) {
        if (call != 0) Log.i(TAG, "call $call: $step")
    }

    /** the call by her name this exchange is (its number), 0 when it isn't one */
    private var call = 0
    private var calls = 0

    /** The language of `text` (Whisper's code), English or the second
     * ([Languages.of]); `heardAs`, what the ears said it was. */
    private suspend fun languageOf(text: String, heardAs: String?): String {
        val second = effectiveSecond() ?: return "en"
        return Languages.of(text, heardAs, second) { detectedLanguage(it) }
    }

    /** The language Android's own classifier finds in `text`, when it's sure
     * enough (a watch without one: none). It reads a model: never on the main thread. */
    private suspend fun detectedLanguage(text: String): String? = withContext(Dispatchers.Default) {
        try {
            val classifier = app.getSystemService(TextClassificationManager::class.java)?.textClassifier ?: return@withContext null
            val found = classifier.detectLanguage(TextLanguage.Request.Builder(text).build())
            if (found.localeHypothesisCount == 0) return@withContext null
            val likeliest = found.getLocale(0)
            // half sure at least: a short phrase is often a guess
            likeliest.language.takeIf { found.getConfidenceScore(likeliest) >= 0.5f }
        } catch (e: RuntimeException) {
            Log.w(TAG, "couldn't tell the language", e)
            null
        }
    }

    /** what the last words [listen] heard were said in (Whisper's code).
     * A field beside its words, not returned with them: [listen]'s callers
     * (a question, her name alone, a follow-up) want the words, and the
     * exchange takes the language as it accepts them ([answeringIn]). */
    private var heardIn = "en"

    /** The language of the question being answered (Whisper's code): each
     * reply is said in its voice, fixed when the reply starts ([sayAsItComes]). */
    @Volatile
    private var answeringIn = "en"

    /** Whether `pcm` counts: always, unless the user asked her to answer only
     * them; then only when it's surely their voice (not learned, too short to
     * tell or another's, and it doesn't). */
    private suspend fun fromTheUser(pcm: ByteArray): Boolean {
        if (!state.value.onlyMe) return true
        return withContext(Dispatchers.Default) { ownVoice.isUser(pcm) }
    }

    /** What was said around her name, by the worker's ears, out of sight;
     * null when they can't hear it (no worker, Settings says the watch hears,
     * or no answer). */
    private suspend fun hearSpoken(pcm: ByteArray): Heard.Words? {
        if (state.value.hearOn != WORKER || !workerAnswers()) return null
        stage = Stage.Listening
        Counts.askedWorker()
        return workerEars.hear(pcm)
    }

    /** Called by her name: she buzzes, shows she's listening, and comes on screen. */
    private fun comeUp() {
        Alerts.buzz(app)
        state.update { it.copy(mood = Mood.Listening, then = null, caption = "", hearing = "", busy = true, awake = true) }
        if (!shown) {
            // dimmed: she wakes the screen; gone: she tries to come up, and a
            // notification can bring her if Android won't
            answers.tryEmit(Unit)
            if (!started) {
                openFace()
                Alerts.called(app)
            }
        }
    }

    /** What was said, or null when there was nothing to ask. A follow-up that
     * hears nothing, or whose wrist goes down, ends quietly. `called`: heard
     * after a call by her name alone, without a tap. */
    private suspend fun listen(followUp: Boolean, called: Boolean = false): String? {
        // paused since the exchange began (her name alone, a follow-up): nothing's heard
        if (!MicGate.mayCapture(state.value)) return null
        // the wrist check takes a moment: Bitty may have gone, or follow-ups off
        if (followUp && (wrist.down() || !state.value.keepListening || !shown || !MicGate.mayCapture(state.value))) return null
        val ears = ears()
        // heard without a tap, it counts only in the user's voice when they
        // asked for that; the watch's own recognizer can't tell, so then only a tap does
        val unasked = followUp || called
        if (unasked && state.value.onlyMe && ears !== workerEars) return null
        workerEars.accept = if (unasked && state.value.onlyMe) ::fromTheUser else null
        // without it every listen is silence, and the worker's ears would be blamed for it
        if (app.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            show(Mood.Surprised, localized("I need the microphone to listen.", "需要麦克风权限。"), localized("Allow it in my app info: Settings, Apps, Bitty, Permissions.", "请在系统设置 → 应用 → Bitty → 权限中允许麦克风。"))
            return null
        }
        if (!ears.available) {
            Log.w(TAG, "no native speech recognizer; server worker configured=${state.value.connected.worker}")
            show(Mood.Surprised, localized("No speech recognition service.", "没有可用的语音识别服务。"), localized("This watch has no Android speech recognizer. Configure your Bitty server’s speech worker, or use text input.", "手表缺少系统语音识别服务。请在 Bitty 服务器配置语音服务，或先使用文字输入。"))
            return null
        }
        stage = Stage.Listening
        // the voice gets ready while the user talks, not after
        if (state.value.speaks && state.value.speakOn == WATCH) watchVoice.warm()
        state.update {
            it.copy(mood = Mood.Listening, then = null, caption = "", hearing = "", replying = "", busy = true, awake = true)
        }
        // only speech recognition takes the microphone from listening in the
        // background, one listener at a time (learning the user's voice is one)
        val heard = microphone.withLock {
            // inside the try: Pause or a tap may end it while the recorder lets go
            try {
                BittyService.hold()
                val hearing = { partial: String -> state.update { it.copy(caption = partial, hearing = partial) } }
                if (!followUp) {
                    val first = ears.listen(hearing)
                    if (!called && ears === listener && first is Heard.Failed && mayHaveWorker() && MicGate.mayCapture(state.value)) {
                        state.update { it.copy(caption = localized("Switching to server recognition. Say it again.", "切换服务器识别，请再说一次。"), hearing = "") }
                        workerEars.listen(hearing)
                    } else first
                } else {
                    coroutineScope {
                        val words = async { ears.listen(hearing) }
                        val dropped = async { wrist.lowered() }
                        select {
                            words.onAwait { dropped.cancel(); it }
                            // the arm went down: what comes now is for someone else, but
                            // what was said before it stands (Hermes still judges it),
                            // partial results or not; a recognizer that never gives
                            // it back doesn't keep Bitty listening
                            dropped.onAwait {
                                if (ears.speaking || state.value.hearing.isNotBlank()) {
                                    ears.stop()
                                    withTimeoutOrNull(STOPPED_WAIT_MS) { words.await() } ?: Heard.Nothing.also { words.cancel() }
                                } else {
                                    words.cancel()
                                    Heard.Nothing
                                }
                            }
                        }
                    }
                }
            } finally {
                BittyService.release()
            }
        }
        return when (heard) {
            is Heard.Words -> heard.text.also { heardIn = languageOf(it, heard.language) }
            Heard.Nothing -> {
                if (followUp) {
                    state.update { it.copy(mood = Mood.Idle, then = null, caption = "", hearing = "") }
                } else {
                    show(Mood.Sleepy, localized("I didn’t hear anything. Tap me to try again.", "没有听清，请点我重试。"), inChat = false)
                }
                null
            }
            is Heard.Failed -> {
                show(
                    Mood.Surprised,
                    localized("I couldn’t listen. Tap me to try again.", "语音识别失败，请点我重试。"),
                    localized("Speech recognition failed: ${recognitionError(heard.error)}.", "语音识别错误：${recognitionError(heard.error, true)}。"),
                )
                null
            }
        }
    }

    /** Asks Hermes and answers; false when Hermes let a `judged` question pass
     * (one that may not be for her, with what he's told of it). That one goes
     * into the chat, and `taken` is called, only once Hermes answers it (or
     * works on it): one he lets pass leaves no trace. */
    private suspend fun askHermes(
        home: Credentials.Home, words: String, judged: String? = null, taken: () -> Unit = {},
    ): Boolean {
        val overheard = judged != null
        stage = Stage.Thinking
        state.update {
            it.copy(
                mood = Mood.Thinking, then = null, caption = if (overheard) "" else words,
                hearing = "", replying = "", busy = true, awake = false,
            )
        }
        if (!overheard) say(Line(mine = true, text = words))
        if (state.value.speaks && state.value.speakOn == WATCH) watchVoice.warm()
        hushed = false
        // Hermes may take a while: the run carries on with the screen off
        BittyService.working(app, true)
        val started = SystemClock.elapsedRealtime()
        val hermes = Hermes(http, home.url, home.key, conversation()).also { hermes = it }
        val saying = Saying()
        // an overheard question waits, unshown, while the reply could still be
        // the quiet answer alone; the reply held meanwhile follows it out
        var pending = overheard
        var held = ""
        fun forBitty() {
            if (!pending) return
            pending = false
            taken()
            say(Line(mine = true, text = words))
            state.update { it.copy(caption = words, replying = it.replying + held) }
            sayAsItComes(saying.add(held))
        }
        val answer = try {
            val told = listOfNotNull(judged, Languages.instructions(effectiveSecond())).joinToString("\n\n")
            val runId = hermes.start(words, told.ifEmpty { null })
            var answer: RunEvent? = null
            hermes.events(runId).collect { event ->
                when (event) {
                    is RunEvent.Delta -> if (pending) {
                        held += event.text
                        if (!Overheard.mayBeQuiet(held)) forBitty()
                    } else {
                        state.update { it.copy(replying = it.replying + event.text) }
                        sayAsItComes(saying.add(event.text))
                    }
                    // what Hermes said before using a tool: said whole, then quiet while it works
                    RunEvent.Interim -> {
                        forBitty()
                        sayAsItComes(saying.endMessage())
                        voiceOut?.close()
                        voiceOut = null
                    }
                    is RunEvent.Approval -> {
                        forBitty()
                        hush() // the question, not the rest of what came before it
                        askForApproval(runId, event)
                    }
                    is RunEvent.Answered ->
                        if (event.closes(state.value.approval?.request?.requestId)) endApproval()
                    is RunEvent.Completed, is RunEvent.Failed -> answer = event
                }
            }
            answer
        } catch (refused: HermesRefused) {
            // what was overheard isn't hers to report on
            if (pending) return quietly("Hermes refused it (${refused.status})")
            traceCall("Hermes refused it (${refused.status})")
            forBitty()
            val why = if (refused.status == 401) localized("Home didn't accept my key.", "服务器未接受设备密钥。") else localized("Home turned me down.", "服务器拒绝了请求。")
            answerWith(Mood.Surprised, why, details = refused.message.orEmpty())
            return true
        } catch (e: IOException) {
            // the kind of failure only: a message may quote what Hermes answered
            Log.w(TAG, "couldn't reach Hermes: ${e.javaClass.simpleName}")
            if (pending) return quietly("couldn't reach Hermes")
            traceCall("couldn't reach Hermes")
            forBitty()
            answerWith(Mood.Offline, localized("I can't reach home.", "无法连接服务器。"))
            return true
        }

        if (pending && (answer !is RunEvent.Completed || Overheard.isQuiet(answer.output))) {
            // not meant for her: back to waiting, as if nothing was heard
            return quietly(if (answer is RunEvent.Completed) "Hermes let it pass" else "Hermes's run didn't finish")
        }
        forBitty()
        stillTalking()
        // a wait worth telling about: buzz and wake the screen for the answer
        if (!shown || SystemClock.elapsedRealtime() - started > LONG_WAIT_MS) Alerts.buzz(app)
        when (answer) {
            is RunEvent.Completed -> {
                traceCall("Hermes answered")
                answerWith(Mood.Happy, spokenPart(answer.output), details = answer.output, unsaid = saying.finish(answer.output))
            }
            is RunEvent.Failed -> {
                traceCall("Hermes's run failed")
                answerWith(Mood.Surprised, localized("Something went wrong at home.", "服务器处理出错。"), details = answer.error)
            }
            else -> {
                traceCall("lost Hermes before it answered")
                answerWith(Mood.Offline, localized("I lost home before it answered.", "回复前与服务器断开连接。"))
            }
        }
        return true
    }

    /** Has the server do what the user said (`run`: one of its commands, or
     * Home Assistant's assistant) and says what came of it; false when it didn't
     * take it, so Hermes is asked instead. */
    private suspend fun runCommand(home: Credentials.Home, words: String, run: suspend () -> String?): Boolean {
        hushed = false
        stage = Stage.Thinking
        state.update {
            it.copy(mood = Mood.Thinking, then = null, caption = words, hearing = "", replying = "", busy = true, awake = false)
        }
        val reply = try {
            run() ?: return false
        } catch (_: IOException) {
            traceCall("couldn't reach home to run it")
            say(Line(mine = true, text = words))
            answerWith(Mood.Offline, localized("I can't reach home.", "无法连接服务器。"))
            return true
        }
        traceCall("ran it at home")
        say(Line(mine = true, text = words))
        answerWith(Mood.Happy, reply)
        return true
    }

    /** The conversation this question goes to: the current one, or a new
     * one after half an hour without a word (see [Conversation]). */
    private fun conversation(): String {
        val now = System.currentTimeMillis()
        val key = Conversation.key(now, settings.getString(CONVERSATION, null), settings.getLong(ASKED_AT, 0L))
        settings.edit {
            putString(CONVERSATION, key)
            putLong(ASKED_AT, now)
        }
        return key
    }

    /** The conversation was just active (a run ended, an approval was
     * answered): its half hour starts again, so a follow-up stays in it. */
    private fun stillTalking() = settings.edit { putLong(ASKED_AT, System.currentTimeMillis()) }

    private fun askForApproval(runId: String, event: RunEvent.Approval) {
        val deadline = event.timeoutSeconds?.let { SystemClock.elapsedRealtime() + it * 1000L }
        val approval = Approval(runId, event, deadline)
        state.update { it.copy(mood = Mood.Asking, approval = approval, awake = true, caption = localized("I need your OK.", "需要你确认。")) }
        val what = event.description.ifBlank { "run a command" }
        say(Line(mine = false, text = "I need your OK to $what."))
        Alerts.buzz(app)
        answers.tryEmit(Unit)
        if (!shown) Alerts.approval(app, what)
        question = speakAside("I need your OK to $what.")
        approvalTimer?.cancel()
        approvalTimer = deadline?.let {
            scope.launch {
                delay(it - SystemClock.elapsedRealtime())
                if (state.value.approval?.request == event) {
                    val assistant = state.value.connected.assistantName
                    say(Line(mine = false, text = "Nobody answered in time, so $assistant denied it."))
                    endApproval(event)
                }
            }
        }
    }

    /** Takes the question down: `request`'s, or whichever is up when Hermes
     * says it was answered. */
    private fun endApproval(request: RunEvent.Approval? = null) {
        if (request != null && state.value.approval?.request != request) return
        approvalTimer?.cancel()
        approvalTimer = null
        question?.cancel() // asked, then answered: not over what comes next
        question = null
        Alerts.clearApproval(app)
        state.update {
            if (it.approval == null) it else it.copy(approval = null, mood = Mood.Thinking, awake = false, caption = "")
        }
    }

    /**
     * Says what's `unsaid` of `spoken`, if replies are spoken, after what was
     * said of it as it streamed in, then shows `after`. A good answer is said
     * with the speaking face; trouble with its own face.
     */
    private suspend fun answerWith(said: Mood, spoken: String, details: String = "", unsaid: String? = spoken) {
        val after = if (said == Mood.Happy && fond) Mood.Love else said
        val trouble = after == Mood.Offline || after == Mood.Surprised
        val reply = when {
            details.isBlank() -> spoken
            trouble -> "$spoken\n\n$details"
            else -> details
        }
        stage = Stage.Speaking
        state.update {
            val mood = if (trouble || !it.speaks) after else Mood.Speaking
            it.copy(mood = mood, then = null, caption = spoken, replying = "", awake = true)
        }
        say(Line(mine = false, text = reply))
        answers.tryEmit(Unit)
        if (!shown) Alerts.answer(app, spoken)
        sayAsItComes(unsaid)
        voiceOut?.close()
        voiceOut = null
        voiceJob?.join()
        // can't-reach-home stays up; the rest settle back to idle
        state.update { it.copy(mood = after, then = if (after == Mood.Offline) null else Mood.Idle) }
    }

    /** Says it in the watch's voice, if replies are spoken. */
    private suspend fun sayOut(text: String, on: String? = null, spoken: Spoken = spoken("en")) {
        if (!state.value.speaks) return
        val parts = Channel<String>(1)
        parts.trySend(text)
        parts.close()
        voice(parts, spoken, on)
    }

    /** Says the parts in `spoken`'s voice, made where Settings picked (or
     * `on`'s): the worker or the watch. */
    private suspend fun voice(parts: ReceiveChannel<String>, spoken: Spoken, on: String? = null): Boolean =
        if ((on ?: state.value.speakOn) == WORKER && workerVoiceAnswers()) workerVoice.say(parts, spoken) else watchVoice.say(parts, spoken)

    /** The ears Settings picked: the worker's, unless the server said it has
     * none or it just didn't answer, or the watch's own. */
    private fun ears(): Ears = if (MicGate.useWorkerForTap(state.value.connected, listener.available, state.value.hearOn == WORKER, workerAnswers())) workerEars else listener

    private fun workerVoiceAnswers(): Boolean = mayHaveWorker() && workerVoiceFailedAt.let { it == null || SystemClock.elapsedRealtime() - it > WORKER_REST_MS }

    private fun effectiveSecond(): String? = Languages.effectiveSecond(state.value.secondLanguage, app.resources.configuration.locales[0])

    private fun localized(english: String, chinese: String): String =
        if (app.resources.configuration.locales[0].language == "zh") chinese else english

    /** A worker the server may have, and that didn't fail a moment ago. */
    private fun workerAnswers(): Boolean =
        mayHaveWorker() && workerFailedAt.let { it == null || SystemClock.elapsedRealtime() - it > WORKER_REST_MS }

    /** A worker the server has, or may have: until it says, the worker is
     * tried, and the watch's own takes over if it doesn't answer. */
    private fun mayHaveWorker() = MicGate.mayHaveWorker(state.value.connected)

    /**
     * Says a part of the answer as soon as it's there, after the parts before
     * it, if replies are spoken and it wasn't hushed. While Hermes is still
     * working, Bitty shows her speaking face for it, then thinks again.
     */
    private fun sayAsItComes(part: String?) {
        if (part == null || hushed || !state.value.speaks) return
        val out = voiceOut ?: Channel<String>(Channel.UNLIMITED).also { out ->
            voiceOut = out
            val spoken = spoken(answeringIn)
            val before = voiceJob
            voiceJob = scope.launch {
                try {
                    before?.join()
                } catch (stopped: CancellationException) {
                    // hushed while waiting its turn: the one still talking stops too
                    withContext(NonCancellable) { before?.cancelAndJoin() }
                    throw stopped
                }
                if (stage == Stage.Thinking) state.update { it.copy(mood = Mood.Speaking, then = null, awake = true) }
                try {
                    // the voice didn't start: the next part tries afresh
                    if (!voice(out, spoken) && voiceOut === out) voiceOut = null
                } finally {
                    if (stage == Stage.Thinking) state.update { it.copy(mood = Mood.Thinking, then = null, awake = false) }
                }
            }
        }
        if (stage == Stage.Thinking) state.update { it.copy(caption = part) }
        out.trySend(part)
    }

    /** Stops saying the answer, and returns once the voice is quiet. */
    private suspend fun hush() {
        voiceOut?.close()
        voiceOut = null
        val talking = voiceJob
        voiceJob = null
        talking?.cancelAndJoin()
    }

    /** Shows a short message under `mood`, and in the chat with its details. */
    private fun show(mood: Mood, caption: String, details: String = "", inChat: Boolean = true) {
        state.update { it.copy(mood = mood, then = Mood.Idle, caption = caption, hearing = "", awake = false) }
        if (inChat) say(Line(mine = false, text = if (details.isEmpty()) caption else "$caption\n\n$details"))
    }

    private fun say(line: Line) = chat.add(line)

    /** What's known without making Bitty (at boot, say). */
    object Kept {
        /** Whether she listens in the background, all day or for her name. */
        fun listensInBackground(context: Context): Boolean =
            context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).let {
                !it.getBoolean(PAUSED, false) && (it.getBoolean(AMBIENT, false) || it.getBoolean(WAKE, false))
            }

        /** Whether she's paused for privacy. */
        fun paused(context: Context): Boolean = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(PAUSED, false)
    }

    private companion object {
        const val TAG = "Bitty"
        const val PREFS = "settings"
        val JSON = "application/json".toMediaType()
        const val SPEAK = "speak"
        const val PAUSED = "paused"
        const val KEEP_LISTENING = "keep_listening"
        const val VOICE = "voice"
        const val AMBIENT = "ambient"
        const val WAKE = "wake"
        const val WAKE_WORDS = "wake_words"
        const val SECOND_LANGUAGE = "second_language"
        const val VOICE_SECOND = "voice_second"
        const val WORKER_VOICE_SECOND = "worker_voice_second"
        const val PAGES = "pages"
        // an older build's: OpenChamber's page before the chat
        const val CHAMBER_FIRST = "chamber_first"
        const val ONLY_ME = "only_me"
        const val HEAR_ON = "hear_on"
        const val SPEAK_ON = "speak_on"
        const val WORKER_VOICE = "worker_voice"
        const val SETTINGS_AT = "settings_changed_at"
        const val SETTINGS_UNSENT = "settings_unsent_changes"
        // renamed when the voices offered change, so the console hears of the new ones
        // the languages whose voices were offered (an older build kept a flag here)
        const val VOICES_OFFERED = "voices_offered_languages"
        const val CONVERSATION = "conversation"
        const val ASKED_AT = "asked_at"
        const val HELLO = "Hi, I'm Bitty. Shall I speak like this?"
        const val REGISTERED = "registered_for_messages"
        const val DAY_MS = 24 * 60 * 60 * 1000L
        const val CAPTION_MS = 5_000L
        const val PAIR_POLL_MS = 3_000L
        const val WATCH_ID = "paired_watch_id"
        const val CONNECTED = "paired_connected"
        const val HELD_FOR = "recordings_held_for"

        /** how long after her name what was said around it may come */
        const val NAME_WAIT_MS = 40_000L

        /** how long what the user said waits for the commands, the first time */
        const val LEARN_WAIT_MS = 2_000L

        /** how long a follow-up cut short by the arm waits for what was heard */
        const val STOPPED_WAIT_MS = 5_000L

        /** longer than this, and the answer buzzes even on screen */
        const val LONG_WAIT_MS = 8_000L

        /** how long a change on the watch waits for the next before they go home together */
        const val SHARE_WAIT_MS = 500L

        /** how often opening her asks home what's connected, OpenChamber and the settings */
        const val ASK_HOME_MS = 5 * 60_000L

        /** how long the watch's own ears and voice stand in after the worker didn't answer */
        const val WORKER_REST_MS = 2 * 60_000L

        /** how long pairing keeps asking through a network that comes and goes */
        const val PAIR_GIVE_UP_MS = 60_000L

        /** What was registered and where, without keeping the endpoint or the key. */
        fun fingerprint(registration: String, home: Credentials.Home): String =
            MessageDigest.getInstance("SHA-256").digest("$registration\n${home.url}\n${home.key}".toByteArray())
                .joinToString("") { "%02x".format(it) }

        fun recognitionError(code: Int, chinese: Boolean = false) = when (code) {
            Heard.SERVER_UNAVAILABLE -> if (chinese) "服务器语音服务不可用，请检查 Bitty Worker" else "server speech worker unavailable"
            Heard.NO_RECOGNIZER -> if (chinese) "手表没有系统语音识别服务" else "no native speech recognizer"
            SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> if (chinese) "没有麦克风权限" else "no microphone permission"
            SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> if (chinese) "识别服务网络不可用" else "no network for recognition"
            SpeechRecognizer.ERROR_RECOGNIZER_BUSY -> if (chinese) "识别服务正忙" else "the recognizer was busy"
            SpeechRecognizer.ERROR_AUDIO -> if (chinese) "麦克风录音失败" else "a microphone error"
            SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED, SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE ->
                if (chinese) "没有此语言的语音模型" else "no speech model for this language"
            else -> "error $code"
        }
    }
}
