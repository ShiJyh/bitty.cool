package cool.bitty.watch

import android.content.Context
import android.os.Looper
import androidx.core.content.ContextCompat
import androidx.core.content.edit
import cool.bitty.watch.server.Pushed

/** The direct stream and UnifiedPush carry identical server message IDs. */
internal object PushDelivery {
    @Synchronized
    fun receive(context: Context, text: String) {
        val (id, pushed) = Pushed.parse(text, System.currentTimeMillis() / 1000) ?: return
        val prefs = context.getSharedPreferences("pushes_seen", Context.MODE_PRIVATE)
        val kept = prefs.getString("pushes_seen", null)
            ?: prefs.getString("seen", null)
        val seen = Pushed.remember(kept?.split(",").orEmpty(), id) ?: return
        prefs.edit(commit = true) { putString("pushes_seen", seen.joinToString(",")) }
        val app = context.applicationContext as BittyApp
        if (Looper.myLooper() == Looper.getMainLooper()) app.bitty.pushed(pushed)
        else ContextCompat.getMainExecutor(context).execute { app.bitty.pushed(pushed) }
    }
}
