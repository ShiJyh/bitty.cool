package cool.bitty.watch

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.VibrationEffect
import android.os.Vibrator
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat

/** How Bitty gets attention when she isn't on screen, or when it matters. */
object Alerts {
    private const val ANSWERS = "answers"
    private const val ANSWER_ID = 2
    private const val APPROVAL_ID = 3
    private const val MESSAGE_IDS = 200 // + up to KEPT_MESSAGES
    private const val KEPT_MESSAGES = 5
    private const val REOPEN_ID = 6 // BittyService uses 1
    private const val CALLED_ID = 7
    private const val CHAMBER_IDS = 100 // + the item's number (1-99)

    /** A short double buzz: an answer is in, or Hermes asks for an OK. */
    fun buzz(context: Context) {
        context.getSystemService(Vibrator::class.java)
            ?.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 60, 80, 60), -1))
    }

    fun answer(context: Context, text: String) = post(context, ANSWER_ID, context.getString(R.string.app_name), text)

    /** A message of Bitty's: each its own, the last few kept, so a second
     * doesn't take the place of the first unread. */
    fun message(context: Context, title: String, text: String) =
        post(context, MESSAGE_IDS + messages++ % KEPT_MESSAGES, title, text)

    private var messages = 0

    fun approval(context: Context, what: String) =
        post(
            context,
            APPROVAL_ID,
            context.getString(R.string.mybitty_alert_approval),
            context.getString(R.string.mybitty_alert_approval_body, what),
            approval = true,
        )

    fun clearApproval(context: Context) = NotificationManagerCompat.from(context).cancel(APPROVAL_ID)

    /** Android won't let her take the microphone in the background until
     * she's been on screen (after a restart): a tap on this opens her. */
    fun reopen(context: Context) =
        post(context, REOPEN_ID, context.getString(R.string.app_name), context.getString(R.string.mybitty_alert_reopen))

    fun clearReopen(context: Context) = NotificationManagerCompat.from(context).cancel(REOPEN_ID)

    /** Called by her name off screen: Android may not let her come up by
     * herself, so a tap on this brings her face, without listening anew. */
    fun called(context: Context) {
        val face = PendingIntent.getActivity(
            context,
            CALLED_ID,
            Intent(context, BittyActivity::class.java).setAction(BittyActivity.SHOW).putExtra(BittyActivity.FACE, true),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        // only while she's listening; full screen where the watch allows it
        // (otherwise a heads-up: she still buzzes and answers aloud)
        val manager = context.getSystemService(NotificationManager::class.java)
        if (!manager.canUseFullScreenIntent()) Log.i("Bitty", "her name: no full-screen notifications allowed")
        post(context, CALLED_ID, context.getString(R.string.app_name), context.getString(R.string.mybitty_alert_listening), face, timeoutMs = 30_000L, fullScreen = true)
    }

    fun clearCalled(context: Context) = NotificationManagerCompat.from(context).cancel(CALLED_ID)

    /** OpenChamber waits on the user for item `item` (`ref`): tapping it opens
     * that item, or says it's already answered. */
    fun chamber(context: Context, item: Int, ref: String, title: String, text: String) {
        val displayTitle = approvalTitleResource(title)?.let { context.getString(it) } ?: title
        val isApproval = isApprovalNoticeTitle(title)
        // Keep the original title and content available; the notification is
        // a preview, never an approval control. Tapping always opens this ref.
        val body = buildList {
            if (displayTitle != title) add(title)
            if (isApproval) approvalWarningResource(text)?.let { add(context.getString(it)) }
            if (text.isNotEmpty()) add(text)
            if (isApproval) add(context.getString(R.string.approval_open_to_review))
        }.joinToString("\n")
        post(context, CHAMBER_IDS + item, displayTitle, body, open(context, item, ref), approval = isApproval)
    }

    /** Clears item `item`'s notification. */
    fun clearChamber(context: Context, item: Int) = NotificationManagerCompat.from(context).cancel(CHAMBER_IDS + item)

    /** Clears the notifications of items no longer waiting: only those
     * posted, each cancel being a call to the system. */
    fun clearChamber(context: Context, keep: List<Int>) {
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.activeNotifications
            .map { it.id }
            .filter { it in CHAMBER_IDS + 1..CHAMBER_IDS + 99 && it - CHAMBER_IDS !in keep }
            .forEach(manager::cancel)
    }

    private fun post(
        context: Context, id: Int, title: String, text: String, tap: PendingIntent = open(context), timeoutMs: Long = 0,
        fullScreen: Boolean = false,
        approval: Boolean = false,
    ) {
        val manager = NotificationManagerCompat.from(context)
        if (!manager.areNotificationsEnabled()) return
        manager.createNotificationChannel(
            NotificationChannel(ANSWERS, context.getString(R.string.mybitty_alert_channel), NotificationManager.IMPORTANCE_HIGH),
        )
        val notification = NotificationCompat.Builder(context, ANSWERS)
            .setSmallIcon(R.drawable.ic_bitty)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setContentIntent(tap)
            .setAutoCancel(true)
            .apply { if (timeoutMs > 0) setTimeoutAfter(timeoutMs) }
            .apply { if (fullScreen) setFullScreenIntent(tap, true) }
            .setCategory(if (approval) NotificationCompat.CATEGORY_REMINDER else NotificationCompat.CATEGORY_MESSAGE)
            .apply { if (approval) setVisibility(NotificationCompat.VISIBILITY_PRIVATE) }
            .build()
        try {
            manager.notify(id, notification)
        } catch (_: SecurityException) {
            // notifications were turned off meanwhile
        }
    }

    /** Opens Bitty where she is, without listening; with `ref`, on that
     * OpenChamber item (`chamber` is its number). */
    fun open(context: Context, chamber: Int = 0, ref: String? = null): PendingIntent = PendingIntent.getActivity(
        context,
        chamber,
        Intent(context, BittyActivity::class.java)
            .setAction(BittyActivity.SHOW)
            // PendingIntent equality ignores extras. The data URI keeps an
            // older item's token tied to its ref if a board ID gets reused.
            .apply { if (ref != null) data = Uri.Builder().scheme("mybitty").authority("chamber").appendPath(ref).build() }
            .putExtra(BittyActivity.CHAMBER, ref),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )
}
