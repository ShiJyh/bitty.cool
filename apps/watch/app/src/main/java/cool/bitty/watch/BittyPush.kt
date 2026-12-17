package cool.bitty.watch

import android.util.Log
import androidx.core.content.ContextCompat
import androidx.core.content.edit
import cool.bitty.watch.server.Push
import cool.bitty.watch.server.Pushed
import org.unifiedpush.android.connector.FailedReason
import org.unifiedpush.android.connector.PushService
import org.unifiedpush.android.connector.data.PushEndpoint
import org.unifiedpush.android.connector.data.PushMessage

/**
 * Bitty's pushes, through UnifiedPush (see [Push]): the server this watch is
 * paired with sends one when Hermes has something to say, when OpenChamber's
 * list changes and when the settings change on the console. Each is shown
 * first; what needs home (OpenChamber's list, the settings, telling the
 * server a new endpoint) is left to [PushWork], never done here: the
 * connector keeps this service only a few seconds.
 */
class BittyPush : PushService() {
    private val bitty get() = (application as BittyApp).bitty

    override fun onNewEndpoint(endpoint: PushEndpoint, instance: String) {
        val keys = endpoint.pubKeySet ?: run {
            Log.w(TAG, "an endpoint without keys: the server only sends sealed")
            return
        }
        Push.keep(this, Push.Registration(endpoint.url, keys.pubKey, keys.auth))
        Log.i(TAG, "a new endpoint, for the server")
        PushWork.register(this)
    }

    override fun onMessage(message: PushMessage, instance: String) {
        // the server seals everything: one that isn't was meant for keys since dropped
        if (!message.decrypted) return
        val (id, pushed) = Pushed.parse(message.content.toString(Charsets.UTF_8), System.currentTimeMillis() / 1000) ?: return
        val prefs = getSharedPreferences(SEEN, MODE_PRIVATE)
        val kept = prefs.getString(SEEN, null)?.split(",").orEmpty()
        val seen = Pushed.remember(kept, id) ?: return
        prefs.edit(commit = true) { putString(SEEN, seen.joinToString(",")) }
        // Bitty is the main thread's; the connector may call from its own
        ContextCompat.getMainExecutor(this).execute { bitty.pushed(pushed) }
    }

    override fun onRegistrationFailed(reason: FailedReason, instance: String) {
        Log.w(TAG, "couldn't register for pushes: $reason")
        Push.failed(this)
    }

    override fun onUnregistered(instance: String) {
        Log.i(TAG, "the push service dropped this watch's registration")
        Push.keep(this, null)
        PushWork.register(this)
    }

    private companion object {
        const val TAG = "BittyPush"
        const val SEEN = "pushes_seen"
    }
}
