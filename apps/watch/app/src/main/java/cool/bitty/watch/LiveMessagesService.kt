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
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.core.content.edit
import cool.bitty.watch.server.Credentials
import kotlinx.coroutines.CompletableDeferred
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
import okhttp3.Response
import okhttp3.sse.EventSource
import okhttp3.sse.EventSourceListener
import okhttp3.sse.EventSources
import java.util.concurrent.TimeUnit
import kotlin.random.Random

/** Optional direct background messages, never a microphone, wake lock or alarm. */
object LiveMessages {
    enum class Status { Off, Connecting, Live, Legacy, Offline, Unauthorized }
    private val current = MutableStateFlow(Status.Off)
    val status = current.asStateFlow()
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
    private var generation = 0
    private val client by lazy {
        bitty.http.newBuilder().readTimeout(80, TimeUnit.SECONDS).build()
    }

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
        if (connection?.isActive != true) connection = scope.launch { connectLoop() }
        return START_STICKY
    }

    private fun notification(text: Int): Notification {
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, getString(R.string.bg_channel), NotificationManager.IMPORTANCE_LOW),
        )
        return NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_bitty)
            .setContentTitle(getString(R.string.bg_title))
            .setContentText(getString(text))
            .setContentIntent(Alerts.open(this))
            .setOnlyAlertOnce(true)
            .setOngoing(true)
            .setShowWhen(false)
            .setLocalOnly(true)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .build()
    }

    private fun update(status: LiveMessages.Status, text: Int) {
        LiveMessages.status(status)
        if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) {
            try { getSystemService(NotificationManager::class.java).notify(ID, notification(text)) }
            catch (_: SecurityException) { /* notifications revoked during connection */ }
        }
    }

    private data class End(val code: Int, val opened: Boolean)

    private suspend fun connectLoop() {
        var backoff = 2_000L
        while (scope.isActive && LiveMessages.enabled(this)) {
            val home = withContext(Dispatchers.IO) { Credentials(this@LiveMessagesService).load() } ?: break
            update(LiveMessages.Status.Connecting, R.string.bg_connecting)
            val end = stream(home)
            when (end.code) {
                401, 403 -> {
                    update(LiveMessages.Status.Unauthorized, R.string.bg_unauthorized)
                    break
                }
                404, 405 -> {
                    // Old Bitty v1.0.1: only poll the existing pending-agent
                    // list every two minutes, never the microphone. Retry SSE
                    // after 30 minutes in case the server has been upgraded.
                    update(LiveMessages.Status.Legacy, R.string.bg_legacy)
                    repeat(15) {
                        if (!LiveMessages.enabled(this) || !Credentials(this).paired()) return
                        bitty.backgroundMessagesSync(syncSettingsToo = false)
                        delay(120_000L)
                    }
                    backoff = 2_000L
                }
                else -> {
                    update(LiveMessages.Status.Offline, R.string.bg_offline)
                    if (end.opened) backoff = 2_000L
                    delay(backoff + Random.nextLong(1000))
                    backoff = minOf(backoff * 2, 120_000L)
                }
            }
        }
        stopSelf()
    }

    private suspend fun stream(home: Credentials.Home): End {
        val serial = ++generation
        val result = CompletableDeferred<End>()
        var opened = false
        val builder = Request.Builder()
            .url(home.url.resolve("v1/watch/events")!!)
            .header("Authorization", "Bearer ${home.key}")
            .header("Accept", "text/event-stream")
        LiveMessages.cursor(this)?.let { builder.header("Last-Event-ID", it) }
        val main = ContextCompat.getMainExecutor(this)
        val source = EventSources.createFactory(client).newEventSource(builder.build(), object : EventSourceListener() {
            override fun onOpen(eventSource: EventSource, response: Response) {
                opened = true
                main.execute { if (serial == generation) update(LiveMessages.Status.Live, R.string.bg_live) }
            }
            override fun onEvent(eventSource: EventSource, id: String?, type: String?, data: String) {
                main.execute {
                    if (serial != generation || !LiveMessages.enabled(this@LiveMessagesService)) return@execute
                    when (type) {
                        "sync" -> scope.launch { bitty.backgroundMessagesSync(syncSettingsToo = true) }
                        "push" -> PushDelivery.receive(this@LiveMessagesService, data)
                    }
                    id?.let { LiveMessages.storeCursor(this@LiveMessagesService, it) }
                }
            }
            override fun onClosed(eventSource: EventSource) { result.complete(End(0, opened)) }
            override fun onFailure(eventSource: EventSource, t: Throwable?, response: Response?) {
                Log.i(TAG, "live connection ended: HTTP ${response?.code ?: 0}")
                result.complete(End(response?.code ?: 0, opened))
            }
        })
        return try { result.await() } finally { generation++; source.cancel() }
    }

    override fun onDestroy() {
        generation++
        LiveMessages.active = false
        scope.cancel()
        if (!LiveMessages.enabled(this)) LiveMessages.status(LiveMessages.Status.Off)
        else if (LiveMessages.status.value != LiveMessages.Status.Unauthorized) LiveMessages.status(LiveMessages.Status.Offline)
        super.onDestroy()
    }

    private companion object {
        const val TAG = "BittyLive"
        const val CHANNEL = "live_messages"
        const val ID = 205
    }
}
