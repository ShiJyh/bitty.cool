package cool.bitty.watch

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * After the watch starts: Android lets Bitty take the microphone in the
 * background only once she's been on screen, so when she listens all day or
 * for her name, she asks to be opened.
 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        if (Bitty.Kept.listensInBackground(context)) Alerts.reopen(context)
        LiveMessages.startIfWanted(context)
    }
}
