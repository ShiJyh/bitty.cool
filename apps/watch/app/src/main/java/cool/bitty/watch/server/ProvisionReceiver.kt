package cool.bitty.watch.server

import android.app.Activity
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import cool.bitty.watch.BittyApp
import java.io.IOException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

/**
 * Pairs the watch over adb, which alone may send this (see the manifest),
 * with a one-time pass the console makes (Settings → Watches → Pair over adb):
 *
 *     adb shell am broadcast -n cool.bitty.watch/.server.ProvisionReceiver \
 *         -a cool.bitty.watch.PAIR --es url https://bitty.example.com --es pass "$PASS"
 *
 * The watch makes its own key, as when it pairs by code.
 */
class ProvisionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val debuggable = context.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0
        val url = Pairing.address(intent.getStringExtra("url").orEmpty(), debuggable)
        val pass = intent.getStringExtra("pass")?.trim().orEmpty()
        if (url == null || pass.isEmpty()) {
            setResult(Activity.RESULT_CANCELED, "need --es url <https://server> and --es pass <the console's pass>", null)
            return
        }
        val pending = goAsync()
        val bitty = (context.applicationContext as BittyApp).bitty
        CoroutineScope(Dispatchers.Main).launch {
            try {
                bitty.pairWithPass(url, pass)
                pending.setResult(Activity.RESULT_OK, "paired with $url", null)
            } catch (e: IOException) {
                pending.setResult(Activity.RESULT_CANCELED, "not paired: ${e.message}", null)
            } finally {
                pending.finish()
            }
        }
    }
}
