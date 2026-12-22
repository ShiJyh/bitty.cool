package cool.bitty.watch

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.BatteryManager
import android.os.IBinder
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.core.content.LocusIdCompat
import androidx.wear.ongoing.OngoingActivity
import androidx.wear.ongoing.Status
import cool.bitty.watch.ambient.Recorder
import cool.bitty.watch.ambient.Wake
import cool.bitty.watch.ambient.Uploads
import cool.bitty.watch.server.Credentials
import java.io.File
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.MainScope
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.plus
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import okhttp3.OkHttpClient

/**
 * Bitty at work off screen, as one foreground service with one ongoing
 * activity (the launcher lists each ongoing activity as an app of its own):
 *
 * - **listening** in the background all day (ambient mode): what's said
 *   around the user kept in pieces ([Recorder]), each sent home once it's
 *   done, where they're transcribed overnight;
 * - **her name**: the same microphone heard for it ([listenForName]), and
 *   what's said around it handed to Bitty.
 *
 *   Only speech recognition needs the microphone otherwise; while it listens,
 *   this holds off ([hold], [release]). Android lets a service that records
 *   start only while its app is on screen: it's started from Settings, and
 *   again (or its recording mended) each time Bitty opens. Turned off, it
 *   sends what it has before it goes.
 * - **working**: Hermes is on something the user asked, so the process
 *   carries on with the wrist down or another app open ([working]).
 *
 * The ongoing activity's chip, on the watch face and in the app list,
 * brings Bitty back.
 */
class BittyService : Service() {
    // a failure nothing else caught is logged, never the end of the process
    private val scope = MainScope() + CoroutineExceptionHandler { _, e -> Log.e(TAG, "unexpected failure", e) }
    private lateinit var dir: File
    private var recorder: Recorder? = null
    private var retry: Job? = null

    /** in the foreground with the microphone */
    private var mic = false

    /** listening was turned off; it goes once what was recorded is sent */
    private var stopping = false

    /** recorders stopped and still finishing their piece */
    private var writing = 0

    /** sends under way */
    private var sends = 0

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        dir = pieces(this)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // brought back after the process ended: listening is as Settings left
        // it, through the same gate as ever (paused: nothing)
        if (intent == null) requests.restore(MicGate.background(bitty.talk.value))
        val wanted = micWanted
        val up = promote()
        // brought back without the microphone: she asks to be opened
        if (intent == null && wanted && !mic) Alerts.reopen(this)
        if (!up || (!micWanted && !working)) {
            // Android wants it in the foreground before it goes, when it can be
            if (!up) goForeground(ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
            quit()
            return START_NOT_STICKY
        }
        if (instance == null) {
            instance = this
            unfinished()
            ensureRecording()
            send()
        }
        // brought back after the system ends it for memory, if Android allows
        return START_STICKY
    }

    override fun onDestroy() {
        finish()
        if (instance === this) instance = null
        scope.cancel()
        super.onDestroy()
    }

    /**
     * In the foreground for what's wanted: with the microphone while
     * listening, if Android allows it now (only while Bitty is on screen,
     * else she starts it again when she opens), and for Hermes while he
     * works. False when it's neither.
     */
    private fun promote(): Boolean {
        val types = if (working) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0
        if (micWanted && goForeground(types or ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)) {
            mic = true
            return true
        }
        mic = false
        requests.clear()
        return working && goForeground(types)
    }

    private fun goForeground(types: Int): Boolean = try {
        startForeground(ID, notification(), types)
        true
    } catch (e: RuntimeException) {
        Log.w(TAG, "can't go to the foreground now", e)
        false
    }

    /** What's wanted of it changed: its notification follows, and it goes
     * once nothing is. */
    private fun update() {
        if (!micWanted && !working) {
            // a piece still on its way home stops it once it's sent
            if (!stopping) quit()
            return
        }
        if (!promote()) {
            finish()
            quit()
            return
        }
        // the recorder does what's wanted: keeping pieces, hearing her name
        recorder?.let { if (!mic || it.keep != listening || it.wake?.names != names) finish() }
        ensureRecording()
    }

    /** What the microphone is wanted for changed: when it's no longer wanted,
     * what it recorded is sent before the service goes (unless Hermes works). */
    private fun changed() {
        if (micWanted) {
            stopping = false
            update()
            return
        }
        stopping = true
        retry?.cancel()
        finish()
        if (writing == 0) send()
    }

    /** Goes, and takes no more requests: one that comes now starts it anew. */
    private fun quit() {
        if (instance === this) instance = null
        stopSelf()
    }

    /** Pieces left half-written when the process last ended: Ogg is written
     * as it goes, so what's there is sent. */
    private fun unfinished() {
        dir.listFiles { file -> file.name.endsWith(Recorder.PART) }?.forEach { part ->
            if (!part.renameTo(File(part.path.removeSuffix(Recorder.PART)))) part.delete()
        }
    }

    private val bitty: Bitty get() = (application as BittyApp).bitty

    /** Recording, while the microphone is wanted and had, unless a
     * conversation holds it, it's stopping or she's paused (Pause clears
     * what's wanted too; this is in case anything ever doesn't). */
    private fun ensureRecording() {
        if (recorder == null && micWanted && mic && !requests.held && !stopping && !bitty.talk.value.paused) record()
    }

    /** Starts the microphone, off the main thread, each piece sent as it's
     * done; one that won't start is tried again shortly. */
    private fun record() {
        retry?.cancel()
        val wake = names?.let { names ->
            Wake(
                assets,
                names,
                heardName = { scope.launch { bitty.heardName() } },
                said = { pcm, fromName -> scope.launch { bitty.heardAfterName(pcm, fromName) } },
            )
        }
        val started = Recorder(assets, dir, keep = listening, wake = wake) { scope.launch { send() } }
        // it's the recorder while it starts: stopped meanwhile ([finish]), it ends as soon as it has
        recorder = started
        scope.launch {
            if (!withContext(Dispatchers.IO) { started.start() }) {
                if (recorder !== started) return@launch
                recorder = null
                Log.w(TAG, "couldn't start recording; trying again")
                retry = scope.launch {
                    delay(RETRY_MS)
                    ensureRecording()
                }
                return@launch
            }
            started.ended.await()
            if (recorder !== started) return@launch
            // the microphone broke off by itself
            recorder = null
            send()
            retry = scope.launch {
                delay(RETRY_MS)
                ensureRecording()
            }
        }
    }

    /** Stops the microphone; its last piece is sent once it's written. */
    private fun finish() {
        val stopped = recorder ?: return
        recorder = null
        stopped.stop()
        writing++
        finishing += stopped.ended
        freeing = stopped.micFreed
        scope.launch {
            stopped.ended.await()
            finishing -= stopped.ended
            writing--
            send()
        }
    }

    /** Sends home the finished pieces. Turning off waits for the last of
     * these, once every piece is written. */
    private fun send() {
        sends++
        scope.launch {
            try {
                drain(this@BittyService)
            } finally {
                sends--
            }
            if (stopping && recorder == null && writing == 0 && sends == 0) {
                stopping = false
                update()
            }
        }
    }

    private fun hold() {
        finish()
    }

    private fun notification(): Notification {
        val manager = NotificationManagerCompat.from(this)
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, getString(R.string.mybitty_service_channel), NotificationManager.IMPORTANCE_LOW),
        )
        OLD_CHANNELS.forEach(manager::deleteNotificationChannel)
        val status = when {
            working -> "Working on it"
            listening -> "Listening in the background"
            else -> "Listening for her name"
        }
        val notification = NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_bitty)
            .setContentTitle(getString(R.string.app_name))
            .setContentText(status)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setCategory(if (working) NotificationCompat.CATEGORY_PROGRESS else NotificationCompat.CATEGORY_SERVICE)
            .setContentIntent(Alerts.open(this))
        OngoingActivity.Builder(this, ID, notification)
            .setStaticIcon(R.drawable.ic_bitty)
            .setTouchIntent(Alerts.open(this))
            // her screen's own: the launcher shows the two as one app
            .setLocusId(LocusIdCompat(LOCUS))
            .setStatus(Status.Builder().addTemplate("${getString(R.string.app_name)}: ${status.lowercase()}").build())
            .build()
            .apply(this)
        return notification.build()
    }

    companion object {
        private const val TAG = "BittyService"
        private const val CHANNEL = "background"
        private val OLD_CHANNELS = listOf("ambient", "working")
        private const val ID = 1 // Alerts uses 2 to 7, 101 to 199 and 200 to 204

        /** Her screen and her ongoing activity are one app to the launcher. */
        const val LOCUS = "bitty"
        private const val RETRY_MS = 30_000L

        /** how long a question waits for the background microphone to close */
        private const val FREE_WAIT_MS = 1_000L

        /** how long forgetting a server waits for the last piece */
        private const val QUIET_WAIT_MS = 5_000L

        /** pieces kept on the watch while home can't be reached, at most */
        private const val MAX_KEPT_BYTES = 300L * 1024 * 1024

        // Bitty's own client, sharing its connections home, with longer limits for a piece
        private var uploads: OkHttpClient? = null

        private fun uploads(app: Context): OkHttpClient = uploads ?: (app as BittyApp).bitty.http.newBuilder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .writeTimeout(60, TimeUnit.SECONDS)
            .build()
            .also { uploads = it }

        private val sending = Mutex()

        // all from the main thread
        private var instance: BittyService? = null

        /** pieces still being written, of a service running or gone */
        private val finishing = mutableSetOf<Deferred<Unit>>()

        /** the microphone of the recorder stopped last, until it's let go */
        private var freeing: Deferred<Unit>? = null

        /** what the microphone is asked for: the truth of it, restored with
         * the service after the process ended */
        private val requests = MicRequests()
        private val listening get() = requests.listening
        private val names get() = requests.names
        private val micWanted get() = requests.wanted

        /** Up with the microphone, as an ongoing activity, all day or for her name. */
        val listensInBackground: Boolean get() = instance?.mic == true
        private var working = false

        /** Where the recorded pieces wait to be sent. */
        fun pieces(context: Context): File = context.filesDir.resolve("ambient").apply { mkdirs() }

        /**
         * Sends home what's waiting, one sender at a time: from the service
         * after each piece, and from Bitty when she opens, so pieces left from
         * when listening was off or home was out of reach still go. When home
         * has been out of reach so long the watch must drop some, the user is told.
         */
        suspend fun drain(context: Context) {
            val app = context.applicationContext
            sending.withLock {
                val dropped = Uploads.drain(uploads(app), Credentials(app), pieces(app), { battery(app) }, MAX_KEPT_BYTES)
                if (dropped > 0) {
                    Log.w(TAG, "dropped the $dropped oldest pieces: home out of reach too long")
                    (app as BittyApp).bitty.message(
                        "Bitty",
                        "I had to drop the oldest $dropped pieces of what I heard: home was out of reach too long.",
                    )
                }
            }
        }

        private fun battery(context: Context): String {
            val manager = context.getSystemService(BatteryManager::class.java)
            val percent = manager.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
            return if (manager.isCharging) "$percent charging" else "$percent"
        }

        /** Listening in the background, started or its recording mended; only
         * works while Bitty is on screen. */
        fun listen(context: Context) {
            requests.listen()
            instance?.changed() ?: start(context)
        }

        /** Stops listening; what's recorded is sent before it goes. */
        fun stopListening() {
            if (requests.stopListening()) instance?.changed()
        }

        /** Paused: nothing is asked of the microphone any more, all day or
         * for her name, whoever asked (Bitty, or a restart that brought it
         * back), and the recorder stops; what it recorded is sent. */
        fun pause() {
            requests.clear()
            instance?.changed()
        }

        /** Listens for her `names` (started or mended, while Bitty is on
         * screen), or stops when they're null; unless they're what's asked
         * already, but `again` (she's opened: the service may be gone). */
        fun listenForName(context: Context, names: List<String>?, again: Boolean = true) {
            if (!requests.listenFor(names) && !again) return
            val running = instance
            if (running != null) running.changed() else if (names != null) start(context)
        }

        /** Stops listening, for her name too, and returns once the microphone
         * is closed and its last piece is written: before what's recorded is
         * deleted, or another server's key takes over the sending. */
        suspend fun quiet() {
            requests.clear()
            instance?.changed()
            // an encoder that hangs mustn't hang pairing with it: a piece cut short is kept as written
            withTimeoutOrNull(QUIET_WAIT_MS) { finishing.toList().forEach { it.await() } }
                ?: Log.w(TAG, "the last piece didn't finish in time")
        }

        /** Hermes is working on something (`on`), or done. */
        fun working(context: Context, on: Boolean) {
            if (working == on) return
            working = on
            val running = instance
            when {
                running != null -> running.update()
                on -> start(context)
                // asked to start and not up yet: onStartCommand sees it isn't wanted
            }
        }

        private fun start(context: Context) {
            try {
                ContextCompat.startForegroundService(context, Intent(context, BittyService::class.java))
            } catch (e: IllegalStateException) {
                // not allowed from the background: a run still goes on while the app lives
                Log.w(TAG, "can't start in the background now", e)
            }
        }

        /** Speech recognition needs the microphone until [release]: returns
         * once the background recorder has let it go, so the two never
         * record at once (the first words would be lost to it). */
        suspend fun hold() {
            try {
                requests.hold(onHeld = { instance?.hold() }) {
                    freeing?.let { closing ->
                        if (withTimeoutOrNull(FREE_WAIT_MS) { closing.await() } == null) Log.w(TAG, "the background microphone didn't close in time")
                    }
                }
            } catch (e: CancellationException) {
                // let go while it waited: the recorder takes the microphone back
                instance?.ensureRecording()
                throw e
            }
        }

        fun release() {
            if (requests.release()) instance?.ensureRecording()
        }
    }
}
