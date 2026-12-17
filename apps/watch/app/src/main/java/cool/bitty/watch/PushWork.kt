package cool.bitty.watch

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.OutOfQuotaPolicy
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf

/**
 * What a push leaves to be done at home, after it was shown: OpenChamber's
 * list fetched, the settings synced, a new endpoint given to the server. As
 * expedited work, so it runs at once with the network, within the system's
 * limits, without holding the push's few seconds or a foreground service.
 */
class PushWork(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val bitty = (applicationContext as BittyApp).bitty
        when (inputData.getString(WHAT)) {
            CHAMBER -> bitty.chamberRefresh()
            SETTINGS -> bitty.syncSettings(offer = false)
            // a server out of reach is asked again, with the system's backoff:
            // 5 retries at WorkManager's default (30 s, doubling) is about a
            // quarter of an hour; past that, the next day's registration
            // ([Push.register], whose endpoint comes back here) tries again
            REGISTER -> if (!bitty.registerForMessages()) return if (runAttemptCount < 5) Result.retry() else Result.failure()
        }
        return Result.success()
    }

    companion object {
        private const val WHAT = "what"
        private const val CHAMBER = "chamber"
        private const val SETTINGS = "settings"
        private const val REGISTER = "register"

        fun chamber(context: Context) = start(context, CHAMBER)

        fun settings(context: Context) = start(context, SETTINGS)

        fun register(context: Context) = start(context, REGISTER)

        /** One of each at a time: a later push's replaces one not yet done,
         * which would fetch the same. */
        private fun start(context: Context, what: String) {
            val work = OneTimeWorkRequestBuilder<PushWork>()
                .setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .setInputData(workDataOf(WHAT to what))
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork("push-$what", ExistingWorkPolicy.REPLACE, work)
        }
    }
}
