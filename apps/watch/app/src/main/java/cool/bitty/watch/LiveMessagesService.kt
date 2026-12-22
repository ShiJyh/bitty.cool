package cool.bitty.watch

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.content.pm.PackageManager
import android.os.IBinder
import android.os.SystemClock
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.core.content.edit
import cool.bitty.watch.server.Credentials
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.plus
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.MainScope
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.Request
import java.io.IOException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.util.concurrent.TimeUnit

/** Optional direct background messages, never a microphone, wake lock or alarm. */
object LiveMessages {
    enum class Status { Off, Connecting, Live, Legacy, Offline, Unauthorized }
    private val current = MutableStateFlow(Status.Off)
    val status = current.asStateFlow()
    private val seconds = MutableStateFlow(120)
    val intervalSeconds = seconds.asStateFlow()
    internal fun interval(value: Int) { seconds.value = value.coerceIn(60, 3600) }
    internal fun status(value: Status) { current.value = value }
    private const val PREFS = "live_messages"
    private const val ENABLED = "enabled"
    private const val CURSOR = "cursor"
    private const val REFS = "refs"
    @Volatile internal var active = false
    private fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    fun enabled(context: Context) = prefs(context).getBoolean(ENABLED, context.packageName.endsWith(".watch6bg"))

    fun setEnabled(context: Context, on: Boolean) {
        prefs(context).edit { putBoolean(ENABLED, on) }
        if (on) startIfWanted(context) else {
            prefs(context).edit { remove(CURSOR); remove(REFS) }
            context.stopService(Intent(context, LiveMessagesService::class.java))
            status(Status.Off)
        }
    }

    fun startIfWanted(context: Context) {
        if (active || !enabled(context) || !Credentials(context).paired()) return
        try {
            ContextCompat.startForegroundService(context, Intent(context, LiveMessagesService::class.java))
        } catch (e: RuntimeException) {
            Log.w("BittyLive", "foreground connection start refused", e)
            status(Status.Offline)
        }
    }

    fun stopForPairing(context: Context) {
        active = false
        context.stopService(Intent(context, LiveMessagesService::class.java))
        prefs(context).edit { remove(CURSOR); remove(REFS) }
        status(Status.Off)
        LiveDiagnostics.reset(context)
    }

    internal fun cursor(context: Context) = prefs(context).getString(CURSOR, null)
    internal fun storeCursor(context: Context, id: String) {
        if (id.length <= 96 && id.matches(Regex("[a-f0-9]+:[0-9]+")))
            prefs(context).edit(commit = true) { putString(CURSOR, id) }
    }

    /** Same board item may arrive via push, stream replay or legacy poll. */
    @Synchronized
    internal fun firstItem(context: Context, ref: String): Boolean {
        if (ref.isBlank() || ',' in ref || ref.length > 256) return true
        val prefs = prefs(context)
        val kept = prefs.getString(REFS, "").orEmpty().split(",").filter { it.isNotBlank() }
        if (ref in kept) return false
        prefs.edit { putString(REFS, (kept + ref).takeLast(160).joinToString(",")) }
        return true
    }
}

class LiveMessagesService : Service() {
    private val scope = MainScope() + CoroutineExceptionHandler { _, e ->
        Log.w(TAG, "background connection failed", e)
        stopSelf()
    }
    private var connection: Job? = null
    private val bitty get() = (application as BittyApp).bitty
    private val client by lazy { bitty.http.newBuilder().callTimeout(20, TimeUnit.SECONDS).build() }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (!LiveMessages.enabled(this) || !Credentials(this).paired()) {
            stopSelf()
            return START_NOT_STICKY
        }
        try {
            startForeground(ID, notification(R.string.bg_connecting), ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        } catch (e: RuntimeException) {
            Log.w(TAG, "foreground notification refused", e)
            stopSelf()
            return START_NOT_STICKY
        }
        LiveMessages.active = true
        if (connection?.isActive != true) {
            LiveDiagnostics.load(this)
            connection = scope.launch { connectLoop() }
        }
        return START_STICKY
    }

    private fun notification(text: Int, seconds: Int = 120): Notification {
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, getString(R.string.bg_channel), NotificationManager.IMPORTANCE_LOW),
        )
        return NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_bitty)
            .setContentTitle(getString(R.string.bg_title))
            .setContentText(if (text == R.string.bg_live) getString(text, seconds) else getString(text))
            .setContentIntent(Alerts.open(this))
            .setOnlyAlertOnce(true)
            .setOngoing(true)
            .setShowWhen(false)
            .setLocalOnly(true)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .build()
    }

    private fun update(status: LiveMessages.Status, text: Int, seconds: Int = LiveMessages.intervalSeconds.value) {
        val changed = LiveMessages.status.value != status || LiveMessages.intervalSeconds.value != seconds
        LiveMessages.interval(seconds)
        LiveMessages.status(status)
        if (changed && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) {
            try { getSystemService(NotificationManager::class.java).notify(ID, notification(text, seconds)) }
            catch (_: SecurityException) { /* notifications revoked during check */ }
        }
    }

    internal data class Batch(val cursor: String?, val seconds: Int, val sync: Boolean, val events: List<String>)

    private data class PollResult(val code: Int, val batch: Batch? = null)

    /** Short HTTPS request then sleep. No EventSource, TCP heartbeat or wakelock. */
    private suspend fun connectLoop() {
        var interval = 120
        var legacyChecks = 0
        var failures = 0
        while (scope.isActive && LiveMessages.enabled(this)) {
            val home = withContext(Dispatchers.IO) { Credentials(this@LiveMessagesService).load() } ?: break
            val started = SystemClock.elapsedRealtime()
            LiveDiagnostics.sample(this)
            var success = false
            val skipProbe = legacyChecks > 0
            val result = if (skipProbe) {
                legacyChecks--
                PollResult(404)
            } else try { poll(home) } catch (e: IOException) {
                Log.i(TAG, "notification check failed: ${e.javaClass.simpleName}")
                PollResult(0)
            } catch (e: IllegalArgumentException) {
                Log.i(TAG, "invalid notification response")
                PollResult(0)
            }
            if (!LiveMessages.enabled(this) || withContext(Dispatchers.IO) { Credentials(this@LiveMessagesService).load() } != home) break
            when (result.code) {
                200 -> {
                    val batch = result.batch ?: break
                    interval = batch.seconds
                    for (event in batch.events) PushDelivery.receive(this, event)
                    // Retry the resync instead of acknowledging an incomplete board fetch.
                    success = !batch.sync || bitty.backgroundMessagesSync(syncSettingsToo = true)
                    if (success) {
                        failures = 0
                        batch.cursor?.let { LiveMessages.storeCursor(this, it) }
                        update(LiveMessages.Status.Live, R.string.bg_live, interval)
                    } else {
                        failures = minOf(failures + 1, 3)
                        update(LiveMessages.Status.Offline, R.string.bg_offline)
                    }
                }
                401, 403 -> {
                    update(LiveMessages.Status.Unauthorized, R.string.bg_unauthorized)
                    LiveDiagnostics.result(this, false, SystemClock.elapsedRealtime() - started)
                    break
                }
                404, 405 -> {
                    // Check the old board only; retry the new endpoint every
                    // fifth poll in case the server has since been upgraded.
                    if (!skipProbe) legacyChecks = 4
                    interval = 120
                    success = bitty.backgroundMessagesSync(syncSettingsToo = false)
                    if (success) {
                        failures = 0
                        update(LiveMessages.Status.Legacy, R.string.bg_legacy, interval)
                    } else {
                        failures = minOf(failures + 1, 3)
                        update(LiveMessages.Status.Offline, R.string.bg_offline)
                    }
                }
                else -> {
                    failures = minOf(failures + 1, 3)
                    update(LiveMessages.Status.Offline, R.string.bg_offline)
                }
            }
            LiveDiagnostics.result(this, success, SystemClock.elapsedRealtime() - started)
            val wait = if (failures == 0) interval else minOf(3600, maxOf(interval, 120) * (1 shl failures))
            delay(wait * 1000L)
        }
        stopSelf()
    }

    private suspend fun poll(home: Credentials.Home): PollResult {
        val builder = Request.Builder()
            .url(LiveDiagnostics.addMetrics(this, home.url.resolve("v1/watch/notifications")!!))
            .header("Authorization", "Bearer ${home.key}")
            .header("Accept", "application/json")
        LiveMessages.cursor(this)?.let { builder.header("Last-Event-ID", it) }
        return client.newCall(builder.build()).await { response ->
            if (!response.isSuccessful) PollResult(response.code)
            else PollResult(200, parseBatch(response.body.string()))
        }
    }

    override fun onDestroy() {
        LiveMessages.active = false
        scope.cancel()
        if (!LiveMessages.enabled(this)) LiveMessages.status(LiveMessages.Status.Off)
        else if (LiveMessages.status.value != LiveMessages.Status.Unauthorized) LiveMessages.status(LiveMessages.Status.Offline)
        super.onDestroy()
    }

    internal companion object {
        fun parseBatch(body: String): Batch {
            val json = Json.parseToJsonElement(body).jsonObject
            val seconds = (json["interval_seconds"]?.jsonPrimitive?.intOrNull ?: 120).coerceIn(60, 3600)
            val cursor = json["cursor"]?.jsonPrimitive?.contentOrNull?.takeIf { it.length <= 96 && it.matches(Regex("[a-f0-9]+:[0-9]+")) }
            val events = json["events"]?.jsonArray.orEmpty().take(128).filterIsInstance<JsonObject>().map { it.toString() }
            return Batch(cursor, seconds, json["sync"]?.jsonPrimitive?.booleanOrNull ?: true, events)
        }
        const val TAG = "BittyLive"
        const val CHANNEL = "live_messages"
        const val ID = 205
    }
}
