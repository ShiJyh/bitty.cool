package cool.bitty.watch

import android.content.Context
import android.os.SystemClock
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import cool.bitty.watch.server.Credentials
import cool.bitty.watch.server.Push
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.IOException
import java.util.concurrent.TimeUnit

/** Best-effort catch-up in shared Push mode; no foreground service or extra socket. */
class PushRecovery(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val context = applicationContext
        fun wanted() = LiveMessages.enabled(context) && LiveMessages.prefersPush(context)
        if (!wanted()) return Result.success()
        val home = Credentials(context).load() ?: return Result.success()
        val bitty = (context as BittyApp).bitty
        if (!Push.ready(context) || Push.refreshDue(context)) {
            bitty.refreshPushRegistration()
        }
        if (!wanted() || Credentials(context).load() != home) return Result.success()
        return if (sync(context, bitty, home) || runAttemptCount >= 3) Result.success() else Result.retry()
    }

    companion object {
        private const val NAME = "shared-push-recovery"

        /** Foreground opening is a user-initiated sync even when periodic recovery is off. */
        suspend fun opened(context: Context, bitty: Bitty) {
            if (!LiveMessages.prefersPush(context)) return
            val home = withContext(Dispatchers.IO) { Credentials(context).load() } ?: return
            sync(context, bitty, home)
        }

        private suspend fun sync(context: Context, bitty: Bitty, home: Credentials.Home): Boolean {
            fun wanted() = LiveMessages.prefersPush(context) && Credentials(context).load() == home
            // The foreground fallback already catches up while running.
            if (!wanted() || LiveMessages.active) return true
            val started = SystemClock.elapsedRealtime()
            LiveDiagnostics.load(context)
            LiveDiagnostics.sample(context)
            val client = bitty.http.newBuilder().callTimeout(20, TimeUnit.SECONDS).build()
            val result = try { LiveMessagesService.poll(context, client, home) } catch (_: IOException) {
                LiveDiagnostics.result(context, false, SystemClock.elapsedRealtime() - started)
                return false
            }
            if (!wanted()) return true
            val ok = withContext(Dispatchers.Main) {
                val batch = result.batch
                when {
                    result.code == 200 && batch != null -> {
                        for (event in batch.events) PushDelivery.receive(context, event)
                        val synced = !batch.sync || bitty.backgroundMessagesSync(syncSettingsToo = true)
                        if (synced && wanted()) batch.cursor?.let { LiveMessages.storeCursor(context, it) }
                        synced
                    }
                    result.code == 404 || result.code == 405 -> bitty.backgroundMessagesSync(syncSettingsToo = false)
                    else -> false
                }
            }
            LiveDiagnostics.result(context, ok, SystemClock.elapsedRealtime() - started)
            return ok || result.code == 401 || result.code == 403
        }
        fun schedule(context: Context) {
            val work = PeriodicWorkRequestBuilder<PushRecovery>(15, TimeUnit.MINUTES)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork(NAME, ExistingPeriodicWorkPolicy.KEEP, work)
        }
        fun cancel(context: Context) {
            WorkManager.getInstance(context).cancelUniqueWork(NAME)
        }
    }
}
